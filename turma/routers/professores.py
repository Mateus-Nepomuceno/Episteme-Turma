from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from turma.database import get_session
from turma.models import Professor
from turma.schemas import (
    FiltroPaginacao,
    Mensagem,
    ProfessorCreate,
    ProfessorList,
    ProfessorPublic,
    ProfessorUpdate,
)
from turma.security import (
    CurrentUser,
    exigir_admin,
    exigir_dono_ou_admin,
    get_current_user,
)
from turma.usuarios import (
    dados_usuario,
    provisionar_usuario_identidade,
    usuario_id_por_matricula,
)

router = APIRouter(prefix='/professores', tags=['professores'])


def _publico(
    session: Session, professor: Professor, matricula: str | None = None
) -> ProfessorPublic:
    cache = dados_usuario(session, professor.usuario_id)
    return ProfessorPublic(
        id=professor.id,
        usuario_id=professor.usuario_id,
        matricula_id=matricula or (cache.matricula if cache is not None else None),
        ativo=professor.ativo,
        nome=professor.nome or (cache.nome if cache is not None else None),
    )


@router.post('/', status_code=HTTPStatus.CREATED, response_model=ProfessorPublic)
def create_professor(
    professor: ProfessorCreate,
    session: Annotated[Session, Depends(get_session)],
    current_user: Annotated[CurrentUser, Depends(exigir_admin)],
):
    matricula_final = professor.matricula_id
    nome_final = professor.nome
    if matricula_final is not None:
        usuario_id = usuario_id_por_matricula(matricula_final)
        if usuario_id is None:
            raise HTTPException(
                status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
                detail='Matrícula não encontrada no serviço de identidade',
            )
    else:
        provisionado = provisionar_usuario_identidade(
            session,
            'professor',
            usuario_id=professor.usuario_id,
            nome=professor.nome,
            email=professor.email,
        )
        if provisionado is None:
            raise HTTPException(
                status_code=HTTPStatus.SERVICE_UNAVAILABLE,
                detail='Não foi possível gerar matrícula no serviço de identidade',
            )
        usuario_id, matricula_final, nome_gerado = provisionado
        nome_final = nome_final or nome_gerado

    db_professor = session.scalar(select(Professor).where(Professor.usuario_id == usuario_id))

    if db_professor:
        raise HTTPException(
            status_code=HTTPStatus.CONFLICT, detail='Professor já cadastrado'
        )

    db_professor = Professor(
        usuario_id=usuario_id,
        ativo=professor.ativo,
        nome=nome_final,
    )

    session.add(db_professor)
    session.commit()
    session.refresh(db_professor)

    return _publico(session, db_professor, matricula_final)


@router.get('/', response_model=ProfessorList)
def read_professores(
    filter: Annotated[FiltroPaginacao, Depends()],
    session: Annotated[Session, Depends(get_session)],
    current_user: Annotated[CurrentUser, Depends(exigir_admin)],
    busca: str | None = None,
    ativo: bool | None = None,
):
    consulta = select(Professor)
    if ativo is not None:
        consulta = consulta.where(Professor.ativo.is_(ativo))

    termo = (busca or '').strip().casefold()
    if termo:
        professores = session.scalars(consulta).all()
        publicos = [_publico(session, p) for p in professores]
        filtrados = [
            p
            for p in publicos
            if termo in (p.nome or '').casefold()
            or termo in (p.matricula_id or '').casefold()
        ]
        return {
            'professores': filtrados[
                filter.offset : filter.offset + filter.limit
            ]
        }

    professores = session.scalars(
        consulta.offset(filter.offset).limit(filter.limit)
    ).all()
    return {'professores': [_publico(session, p) for p in professores]}


@router.get('/usuario_id/{professor_usuario_id}', response_model=ProfessorPublic)
def read_professor_usuario_id(
    professor_usuario_id: UUID,
    session: Annotated[Session, Depends(get_session)],
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
):
    exigir_dono_ou_admin(current_user, professor_usuario_id)

    professor = session.scalar(
        select(Professor).where(Professor.usuario_id == professor_usuario_id)
    )

    if not professor:
        raise HTTPException(
            status_code=HTTPStatus.NOT_FOUND,
            detail='Professor não encontrado',
        )

    return _publico(session, professor)


@router.get('/{professor_id}', response_model=ProfessorPublic)
def read_professor(
    professor_id: UUID,
    session: Annotated[Session, Depends(get_session)],
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
):
    professor = session.scalar(select(Professor).where(Professor.id == professor_id))

    if not professor:
        raise HTTPException(status_code=404, detail='Professor não encontrado')

    exigir_dono_ou_admin(current_user, professor.usuario_id)

    return _publico(session, professor)


@router.put('/{professor_id}', response_model=ProfessorPublic)
def update_professor(
    professor_id: UUID,
    professor: ProfessorCreate,
    session: Annotated[Session, Depends(get_session)],
    current_user: Annotated[CurrentUser, Depends(exigir_admin)],
):
    db_professor = session.scalar(select(Professor).where(Professor.id == professor_id))

    if not db_professor:
        raise HTTPException(
            status_code=HTTPStatus.NOT_FOUND,
            detail='Professor não encontrado'
        )

    if (
        professor.matricula_id is not None
        and usuario_id_por_matricula(professor.matricula_id)
        != db_professor.usuario_id
    ):
        raise HTTPException(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            detail='A matrícula não pode ser alterada',
        )

    db_professor.ativo = professor.ativo
    if professor.nome is not None:
        db_professor.nome = professor.nome
    session.commit()
    session.refresh(db_professor)
    return _publico(session, db_professor)


@router.patch('/{professor_id}', response_model=ProfessorPublic)
def patch_professor(
    professor_id: UUID,
    professor: ProfessorUpdate,
    session: Annotated[Session, Depends(get_session)],
    current_user: Annotated[CurrentUser, Depends(exigir_admin)],
):
    db_professor = session.scalar(
        select(Professor).where(Professor.id == professor_id)
    )

    if not db_professor:
        raise HTTPException(
            status_code=HTTPStatus.NOT_FOUND,
            detail='Professor não encontrado',
        )

    atualizacoes = professor.model_dump(exclude_unset=True)
    if 'nome' in atualizacoes:
        db_professor.nome = atualizacoes['nome']
    if 'ativo' in atualizacoes and atualizacoes['ativo'] is not None:
        db_professor.ativo = atualizacoes['ativo']

    session.commit()
    session.refresh(db_professor)
    return _publico(session, db_professor)


@router.delete('/{professor_id}', response_model=Mensagem)
def delete_professor(
    professor_id: UUID,
    session: Annotated[Session, Depends(get_session)],
    current_user: Annotated[CurrentUser, Depends(exigir_admin)],
):
    db_professor = session.scalar(select(Professor).where(Professor.id == professor_id))

    if not db_professor:
        raise HTTPException(
            status_code=HTTPStatus.NOT_FOUND, detail='Professor não encontrado'
        )

    session.delete(db_professor)
    session.commit()

    return {'mensagem': 'Professor deletado'}
