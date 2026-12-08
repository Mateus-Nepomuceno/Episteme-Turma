from dataclasses import dataclass
from datetime import time
from http import HTTPStatus
from pathlib import Path
import re
from typing import Annotated
import unicodedata
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from turma.database import get_session
from turma.models import (
    Aluno,
    DiaSemana,
    Horario,
    Professor,
    Turma,
    TurmaAluno,
)
from turma.permissoes import pode_acessar_turma
from turma.schemas import (
    PERIODO_LETIVO_PATTERN,
    AlunoTurmaPublic,
    AvisoTurma,
    DocumentoTurmaUploadPublic,
    FiltroPaginacao,
    HorarioTurmaPublic,
    Mensagem,
    ProfessorTurmaPublic,
    TurmaAlunoList,
    TurmaCreate,
    TurmaList,
    TurmaOfertaList,
    TurmaOfertaPublic,
    TurmaPublic,
)
from turma.security import (
    CurrentUser,
    exigir_admin,
    exigir_dono_ou_admin,
    get_current_user,
    get_usuario_opcional,
)
from turma.settings import Settings
from turma.usuarios import dados_usuario, preencher_turmas

router = APIRouter(prefix='/turmas', tags=['turmas'])

TAMANHO_MAXIMO_DOCUMENTO = 25 * 1024 * 1024


def _gerar_codigo_turma(session: Session, materia: str) -> str:
    normalizado = unicodedata.normalize('NFKD', materia or '')
    letras = ''.join(
        ch for ch in normalizado.encode('ascii', 'ignore').decode() if ch.isalpha()
    ).upper()
    prefixo = letras[:4] if len(letras) >= 3 else 'TRM'

    existentes = [
        c
        for c in session.scalars(
            select(Turma.codigo).where(Turma.codigo.is_not(None))
        ).all()
        if c
    ]
    existentes_set = {c.upper() for c in existentes}
    padrao = re.compile(rf'^{re.escape(prefixo)}(\d+)$', re.IGNORECASE)
    numeros = [
        int(match.group(1))
        for c in existentes
        if (match := padrao.match(c)) is not None
    ]
    proximo = max(numeros, default=0) + 1
    while f'{prefixo}{proximo:04d}' in existentes_set:
        proximo += 1
    return f'{prefixo}{proximo:04d}'


@dataclass(frozen=True)
class FiltroOferta:
    disciplina: str | None = None
    codigo: str | None = None
    dia_semana: DiaSemana | None = None
    horario_inicio: time | None = None
    horario_fim: time | None = None


def _pode_gerenciar_turma(
    current_user: CurrentUser, professor: Professor | None
) -> bool:
    if current_user.e_admin:
        return True

    return professor is not None and professor.usuario_id == current_user.id


def _turma_visivel(turma: Turma, current_user: CurrentUser | None) -> TurmaPublic:
    dados = TurmaPublic.model_validate(turma)

    if current_user is not None and _pode_gerenciar_turma(current_user, turma.professor):
        return dados

    return dados.model_copy(update={'alunos': []})


def _serializar_avisos(avisos: list[AvisoTurma]) -> list[dict]:
    return [aviso.model_dump(mode='json') for aviso in avisos]


def _exigir_apenas_conteudo(db_turma: Turma, turma: TurmaCreate) -> None:
    alteracoes_administrativas = (
        turma.codigo != db_turma.codigo
        or turma.curso_id != db_turma.curso_id
        or turma.periodo_letivo != db_turma.periodo_letivo
        or turma.capacidade != db_turma.capacidade
        or turma.professor_id != db_turma.professor_id
        or (
            'aluno_ids' in turma.model_fields_set
            and {aluno.id for aluno in db_turma.alunos}
            != set(turma.aluno_ids)
        )
    )

    if alteracoes_administrativas:
        raise HTTPException(
            status_code=HTTPStatus.FORBIDDEN,
            detail='Apenas administradores podem alterar código, curso, período, capacidade, professor ou alunos',
        )


def _buscar_alunos(session: Session, aluno_ids: list[UUID]) -> list[Aluno]:
    alunos = list(
        session.scalars(select(Aluno).where(Aluno.id.in_(aluno_ids))).all()
    )

    if len(alunos) != len(aluno_ids):
        raise HTTPException(
            status_code=HTTPStatus.NOT_FOUND,
            detail='Um ou mais alunos não foram encontrados',
        )

    return alunos


def _buscar_professor(
    session: Session, professor_id: UUID | None
) -> Professor | None:
    if professor_id is None:
        return None

    return session.get(Professor, professor_id)


def _horario_corresponde(
    horario: Horario,
    dia_semana: DiaSemana | None,
    horario_inicio: time | None,
    horario_fim: time | None,
) -> bool:
    if dia_semana is not None and horario.dia_semana != dia_semana:
        return False

    if horario_inicio is not None and horario.horario_inicio < horario_inicio:
        return False

    return not (horario_fim is not None and horario.horario_fim > horario_fim)


def _turma_corresponde_filtros(turma: Turma, filtro: FiltroOferta) -> bool:
    if filtro.disciplina and (
        filtro.disciplina.casefold() not in turma.materia.casefold()
    ):
        return False

    if filtro.codigo and (
        (turma.codigo or '').casefold() != filtro.codigo.casefold()
    ):
        return False

    if (
        filtro.dia_semana is None
        and filtro.horario_inicio is None
        and filtro.horario_fim is None
    ):
        return True

    return any(
        _horario_corresponde(
            horario,
            filtro.dia_semana,
            filtro.horario_inicio,
            filtro.horario_fim,
        )
        for horario in turma.horarios
    )


def _montar_oferta(turma: Turma) -> TurmaOfertaPublic:
    vagas_disponiveis = None

    if turma.capacidade is not None:
        matriculados = sum(1 for aluno in turma.alunos if aluno.ativo)
        vagas_disponiveis = max(turma.capacidade - matriculados, 0)

    professor = (
        ProfessorTurmaPublic.model_validate(turma.professor)
        if turma.professor is not None
        else None
    )

    return TurmaOfertaPublic(
        id=turma.id,
        nome=turma.nome,
        codigo=turma.codigo,
        materia=turma.materia,
        curso_id=turma.curso_id,
        periodo_letivo=turma.periodo_letivo,
        capacidade=turma.capacidade,
        vagas_disponiveis=vagas_disponiveis,
        professor=professor,
        horarios=[
            HorarioTurmaPublic.model_validate(horario)
            for horario in turma.horarios
        ],
    )


@router.post('/', status_code=HTTPStatus.CREATED, response_model=TurmaPublic)
def create_turma(
    turma: TurmaCreate,
    session: Annotated[Session, Depends(get_session)],
    current_user: Annotated[CurrentUser, Depends(exigir_admin)],
):
    db_turma = session.scalar(
        select(Turma).where(
            (Turma.nome == turma.nome) & (Turma.professor_id == turma.professor_id)
        )
    )

    if db_turma:
        raise HTTPException(
            status_code=HTTPStatus.CONFLICT, detail='Turma já existe'
        )

    professor = None

    if turma.professor_id is not None:
        professor = session.get(Professor, turma.professor_id)

        if not professor:
            raise HTTPException(
                status_code=HTTPStatus.NOT_FOUND, detail='Professor não existe'
            )

    alunos: list[Aluno] = list(
        session.scalars(
            select(Aluno).where(Aluno.id.in_(turma.aluno_ids))
        ).all()
    )

    if len(alunos) != len(turma.aluno_ids):
        raise HTTPException(
            status_code=HTTPStatus.NOT_FOUND, detail='Um ou mais alunos não foram encontrados'
        )

    codigo_final = turma.codigo or _gerar_codigo_turma(session, turma.materia)

    db_turma = Turma(
        nome=turma.nome,
        codigo=codigo_final,
        materia=turma.materia,
        curso_id=turma.curso_id,
        periodo_letivo=turma.periodo_letivo,
        capacidade=turma.capacidade,
        professor_id=turma.professor_id,
        documentos=turma.documentos,
        avisos=_serializar_avisos(turma.avisos),
        professor=professor,
        alunos=alunos
    )

    session.add(db_turma)
    session.commit()
    session.refresh(db_turma)
    preencher_turmas(session, [db_turma])

    return db_turma


@router.get('/', response_model=TurmaList)
def read_turmas(
    filter: Annotated[FiltroPaginacao, Depends()],
    session: Annotated[Session, Depends(get_session)],
    current_user: Annotated[CurrentUser | None, Depends(get_usuario_opcional)],
):
    turmas = session.scalars(select(Turma).offset(filter.offset).limit(filter.limit)).all()
    preencher_turmas(session, turmas)
    return {'turmas': [_turma_visivel(turma, current_user) for turma in turmas]}


@router.get(
    '/ofertas',
    response_model=TurmaOfertaList,
    dependencies=[Depends(get_current_user)],
)
def read_ofertas_turmas(
    curso_id: UUID,
    periodo_letivo: Annotated[str, Query(pattern=PERIODO_LETIVO_PATTERN)],
    session: Annotated[Session, Depends(get_session)],
    filter: Annotated[FiltroPaginacao, Depends()],
    filtro: Annotated[FiltroOferta, Depends()],
):
    if (
        filtro.horario_inicio
        and filtro.horario_fim
        and filtro.horario_inicio > filtro.horario_fim
    ):
        raise HTTPException(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            detail='Horário de início deve ser anterior ao horário de fim',
        )

    turmas = session.scalars(
        select(Turma)
        .where(
            Turma.curso_id == curso_id,
            Turma.periodo_letivo == periodo_letivo,
        )
        .order_by(Turma.nome, Turma.id)
    ).all()

    turmas_filtradas = [
        turma for turma in turmas if _turma_corresponde_filtros(turma, filtro)
    ]

    pagina = turmas_filtradas[filter.offset : filter.offset + filter.limit]

    preencher_turmas(session, pagina)
    return {'turmas': [_montar_oferta(turma) for turma in pagina]}


@router.get(
    '/aluno/{aluno_id}',
    response_model=TurmaAlunoList,
)
def read_turmas_aluno(
    aluno_id: UUID,
    session: Annotated[Session, Depends(get_session)],
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
):
    aluno = session.scalar(select(Aluno).where(Aluno.id == aluno_id))

    if not aluno:
        raise HTTPException(
            status_code=HTTPStatus.NOT_FOUND, detail='Aluno não encontrado'
        )

    exigir_dono_ou_admin(current_user, aluno.usuario_id)

    turmas = session.scalars(
        select(Turma)
        .join(TurmaAluno, TurmaAluno.turma_id == Turma.id)
        .where(TurmaAluno.aluno_id == aluno.id)
        .order_by(Turma.nome, Turma.id)
    ).all()

    preencher_turmas(session, turmas)

    return {'turmas': turmas}


@router.get(
    '/professor/{professor_id}',
    response_model=TurmaList,
)
def read_turmas_professor(
    professor_id: UUID,
    session: Annotated[Session, Depends(get_session)],
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
):
    professor = session.scalar(
        select(Professor).where(Professor.id == professor_id)
    )

    if not professor:
        raise HTTPException(
            status_code=HTTPStatus.NOT_FOUND, detail='Professor não encontrado'
        )

    exigir_dono_ou_admin(current_user, professor.usuario_id)

    turmas = session.scalars(
        select(Turma)
        .where(Turma.professor_id == professor.id)
        .order_by(Turma.nome, Turma.id)
    ).all()

    preencher_turmas(session, turmas)

    return {'turmas': [_turma_visivel(turma, current_user) for turma in turmas]}


@router.get('/{turma_id}/alunos', response_model=list[AlunoTurmaPublic])
def read_alunos_turma(
    turma_id: UUID,
    session: Annotated[Session, Depends(get_session)],
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
):
    """Lista os alunos matriculados; acesso restrito ao docente da turma/admin."""
    turma = session.get(Turma, turma_id)
    if turma is None:
        raise HTTPException(
            status_code=HTTPStatus.NOT_FOUND, detail='Turma não encontrada'
        )
    professor = _buscar_professor(session, turma.professor_id)
    if not _pode_gerenciar_turma(current_user, professor):
        raise HTTPException(
            status_code=HTTPStatus.FORBIDDEN, detail='Permissão negada'
        )

    alunos = session.scalars(
        select(Aluno)
        .join(TurmaAluno, TurmaAluno.aluno_id == Aluno.id)
        .where(TurmaAluno.turma_id == turma.id)
        .order_by(Aluno.id)
    ).all()
    resultado = []
    for aluno in alunos:
        cache = dados_usuario(session, aluno.usuario_id)
        resultado.append(
            AlunoTurmaPublic(
                id=aluno.id,
                usuario_id=aluno.usuario_id,
                matricula_id=cache.matricula if cache else None,
                nome=cache.nome if cache else None,
                curso_id=aluno.curso_id,
                ativo=aluno.ativo,
            )
        )
    return resultado


@router.get('/{turma_id}', response_model=TurmaPublic)
def read_turma(
    turma_id: UUID,
    session: Annotated[Session, Depends(get_session)],
    current_user: Annotated[CurrentUser | None, Depends(get_usuario_opcional)],
):
    turma = session.scalar(select(Turma).where(Turma.id == turma_id))

    if not turma:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail='Turma não encontrada')

    preencher_turmas(session, [turma])
    return _turma_visivel(turma, current_user)


@router.put('/{turma_id}', response_model=TurmaPublic)
def update_turma(
    turma_id: UUID,
    turma: TurmaCreate,
    session: Annotated[Session, Depends(get_session)],
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
):
    db_turma = session.scalar(select(Turma).where(Turma.id == turma_id))

    if not db_turma:
        raise HTTPException(
            status_code=HTTPStatus.NOT_FOUND,
            detail='Turma não encontrada'
        )

    professor_atual = _buscar_professor(session, db_turma.professor_id)

    if not _pode_gerenciar_turma(current_user, professor_atual):
        raise HTTPException(
            status_code=HTTPStatus.FORBIDDEN, detail='Permissão negada'
        )

    if not current_user.e_admin:
        _exigir_apenas_conteudo(db_turma, turma)

    novo_professor = None

    if turma.professor_id is not None:
        novo_professor = session.get(Professor, turma.professor_id)

        if not novo_professor:
            raise HTTPException(
                status_code=HTTPStatus.NOT_FOUND, detail='Professor não existe'
            )

    db_turma.nome = turma.nome
    db_turma.materia = turma.materia
    db_turma.documentos = turma.documentos
    db_turma.avisos = _serializar_avisos(turma.avisos)

    if current_user.e_admin:
        if turma.codigo is not None:
            db_turma.codigo = turma.codigo
        db_turma.curso_id = turma.curso_id
        db_turma.periodo_letivo = turma.periodo_letivo
        db_turma.capacidade = turma.capacidade
        db_turma.professor_id = turma.professor_id
        db_turma.professor = novo_professor

    if 'aluno_ids' in turma.model_fields_set:
        db_turma.alunos = _buscar_alunos(session, turma.aluno_ids)

    session.commit()
    session.refresh(db_turma)
    preencher_turmas(session, [db_turma])
    return db_turma


@router.post(
    '/{turma_id}/documentos/arquivo',
    status_code=HTTPStatus.CREATED,
    response_model=DocumentoTurmaUploadPublic,
)
def upload_documento_turma(
    turma_id: UUID,
    arquivo: Annotated[UploadFile, File()],
    session: Annotated[Session, Depends(get_session)],
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
):
    turma = session.get(Turma, turma_id)
    if turma is None:
        raise HTTPException(
            status_code=HTTPStatus.NOT_FOUND, detail='Turma não encontrada'
        )

    professor = _buscar_professor(session, turma.professor_id)
    if not _pode_gerenciar_turma(current_user, professor):
        raise HTTPException(
            status_code=HTTPStatus.FORBIDDEN, detail='Permissão negada'
        )

    conteudo = arquivo.file.read(TAMANHO_MAXIMO_DOCUMENTO + 1)
    if len(conteudo) > TAMANHO_MAXIMO_DOCUMENTO:
        raise HTTPException(
            status_code=HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
            detail='O arquivo excede o tamanho máximo permitido',
        )

    nome = Path(arquivo.filename or 'documento').name
    arquivo_id = uuid4()
    pasta = (
        Path(Settings().DIRETORIO_ARMAZENAMENTO)
        / 'turmas'
        / str(turma.id)
        / str(arquivo_id)
    )
    pasta.mkdir(parents=True, exist_ok=True)
    caminho = pasta / nome
    caminho.write_bytes(conteudo)

    url = f'/turmas/{turma.id}/documentos/arquivo/{arquivo_id}/{nome}'
    documentos_atualizados = list(turma.documentos or [])
    documentos_atualizados.append(url)
    turma.documentos = documentos_atualizados
    session.commit()
    session.refresh(turma)

    return DocumentoTurmaUploadPublic(
        nome=nome,
        url=url,
        documentos=list(turma.documentos or []),
    )


@router.get('/{turma_id}/documentos/arquivo/{arquivo_id}/{nome_arquivo}')
def download_documento_turma(
    turma_id: UUID,
    arquivo_id: UUID,
    nome_arquivo: str,
    session: Annotated[Session, Depends(get_session)],
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
):
    turma = session.get(Turma, turma_id)
    if turma is None or not pode_acessar_turma(session, current_user, turma):
        raise HTTPException(
            status_code=HTTPStatus.NOT_FOUND, detail='Arquivo não encontrado'
        )

    nome_seguro = Path(nome_arquivo).name
    if nome_seguro != nome_arquivo:
        raise HTTPException(
            status_code=HTTPStatus.NOT_FOUND, detail='Arquivo não encontrado'
        )

    caminho = (
        Path(Settings().DIRETORIO_ARMAZENAMENTO)
        / 'turmas'
        / str(turma.id)
        / str(arquivo_id)
        / nome_seguro
    )
    if not caminho.is_file():
        raise HTTPException(
            status_code=HTTPStatus.NOT_FOUND, detail='Arquivo não encontrado'
        )

    return FileResponse(caminho, filename=nome_seguro)


@router.delete('/{turma_id}', response_model=Mensagem)
def delete_turma(
    turma_id: UUID,
    session: Annotated[Session, Depends(get_session)],
    current_user: Annotated[CurrentUser, Depends(exigir_admin)],
):
    db_turma = session.scalar(select(Turma).where(Turma.id == turma_id))

    if not db_turma:
        raise HTTPException(
            status_code=HTTPStatus.NOT_FOUND, detail='Turma não encontrada'
        )

    session.delete(db_turma)
    session.commit()

    return {'mensagem': 'Turma deletada'}
