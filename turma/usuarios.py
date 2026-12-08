from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from turma.identidade_client import (
    buscar_usuario,
    buscar_usuario_por_matricula,
    provisionar_usuario,
)
from turma.models import UsuarioCache

VALIDADE_CACHE = timedelta(hours=1)


def dados_usuario(session: Session, usuario_id: UUID) -> UsuarioCache | None:
    cache = session.get(UsuarioCache, usuario_id)
    if cache is not None and datetime.now() - cache.atualizado_em < VALIDADE_CACHE:
        return cache

    dados = buscar_usuario(usuario_id)
    if dados is None:
        return cache

    agora = datetime.now()
    if cache is None:
        cache = UsuarioCache(
            usuario_id=usuario_id,
            nome=dados['nome'],
            matricula=dados['matricula'],
            atualizado_em=agora,
        )
        session.add(cache)
    else:
        cache.nome = dados['nome']
        cache.matricula = dados['matricula']
        cache.atualizado_em = agora
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        cache = session.get(UsuarioCache, usuario_id)
        if cache is not None:
            cache.nome = dados['nome']
            cache.matricula = dados['matricula']
            cache.atualizado_em = agora
            session.commit()
    return cache


def preencher_nome_professor(session: Session, turma) -> None:
    if turma is None or turma.professor is None:
        return
    dados = dados_usuario(session, turma.professor.usuario_id)
    if dados is not None and not turma.professor.nome:
        turma.professor.nome = dados.nome


def preencher_professor(session: Session, professor) -> None:
    if professor is None:
        return
    cache = dados_usuario(session, professor.usuario_id)
    if cache is not None:
        if not professor.nome:
            professor.nome = cache.nome
        professor.matricula_id = cache.matricula
    else:
        professor.matricula_id = None


def preencher_turmas(session: Session, turmas) -> None:
    turmas = [turma for turma in turmas if turma is not None]
    for turma in turmas:
        if turma.professor is not None:
            dados_usuario(session, turma.professor.usuario_id)
        for aluno in turma.alunos:
            dados_usuario(session, aluno.usuario_id)

    for turma in turmas:
        if turma.professor is not None:
            preencher_professor(session, turma.professor)
        for aluno in turma.alunos:
            cache = dados_usuario(session, aluno.usuario_id)
            aluno.matricula_id = cache.matricula if cache is not None else None
            aluno.nome = cache.nome if cache is not None else None


def usuario_id_por_matricula(matricula: str) -> UUID | None:
    dados = buscar_usuario_por_matricula(matricula)
    if dados is None:
        return None
    return UUID(dados['id'])


def matricula_do_usuario(session: Session, usuario_id: UUID) -> str | None:
    cache = dados_usuario(session, usuario_id)
    return cache.matricula if cache is not None else None


def registrar_cache_usuario(
    session: Session, usuario_id: UUID, nome: str, matricula: str | None
) -> UsuarioCache:
    agora = datetime.now()
    cache = session.get(UsuarioCache, usuario_id)
    if cache is None:
        cache = UsuarioCache(
            usuario_id=usuario_id,
            nome=nome,
            matricula=matricula,
            atualizado_em=agora,
        )
        session.add(cache)
    else:
        cache.nome = nome
        cache.matricula = matricula
        cache.atualizado_em = agora
    session.commit()
    return cache


def provisionar_usuario_identidade(
    session: Session,
    perfil: str,
    *,
    usuario_id: UUID | None = None,
    nome: str | None = None,
    email: str | None = None,
    matricula: str | None = None,
) -> tuple[UUID, str, str] | None:
    dados = provisionar_usuario(
        perfil,
        usuario_id=usuario_id,
        nome=nome,
        email=email,
        matricula=matricula,
    )
    if dados is None or not dados.get('id') or not dados.get('matricula'):
        return None

    uid = UUID(str(dados['id']))
    mat = str(dados['matricula'])
    nome_res = str(dados.get('nome') or nome or mat)
    registrar_cache_usuario(session, uid, nome_res, mat)
    return uid, mat, nome_res
