from datetime import datetime, timedelta
from http import HTTPStatus
from uuid import uuid4

from tests.conftest import usuario_da
from turma.app import app
from turma.models import Aluno, Atividade, Entrega, Professor, Turma
from turma.security import CurrentUser, get_current_user


def _criar_cenario(session):
    prof_uid = usuario_da('900')
    aluno_uid = usuario_da('901')
    prof = Professor(usuario_id=prof_uid, ativo=True, nome='Prof. Corrige')
    aluno = Aluno(usuario_id=aluno_uid, curso_id=str(uuid4()), ativo=True)
    session.add_all([prof, aluno])
    session.flush()

    turma = Turma(
        nome='Turma Correcao',
        materia='Engenharia de Software',
        professor_id=prof.id,
        professor=prof,
        alunos=[aluno],
        documentos=[],
        avisos=[],
    )
    session.add(turma)
    session.flush()

    atividade = Atividade(
        turma_id=turma.id,
        titulo='Trabalho Prático 1',
        tipo='entrega',
        categoria='pratica',
        prazo=datetime.now() + timedelta(days=5),
        pontos=10.0,
        publicada=True,
    )
    session.add(atividade)
    session.flush()

    entrega = Entrega(
        atividade_id=atividade.id,
        aluno_id=aluno.id,
        conteudo='Minha resposta',
    )
    session.add(entrega)
    session.commit()
    return prof_uid, aluno_uid, aluno, atividade


def test_professor_lista_e_corrige_entrega(client, session):
    prof_uid, aluno_uid, aluno, atividade = _criar_cenario(session)

    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=prof_uid, email='prof@episteme.edu.br', e_admin=False
    )

    resp_list = client.get(f'/atividades/{atividade.id}/entregas')
    assert resp_list.status_code == HTTPStatus.OK
    assert len(resp_list.json()['entregas']) == 1

    resp_corrigir = client.put(
        f'/atividades/{atividade.id}/entregas/{aluno.id}/correcao',
        json={'nota': 9.5, 'feedback': 'Excelente trabalho'},
    )
    assert resp_corrigir.status_code == HTTPStatus.OK
    body = resp_corrigir.json()
    assert body['nota'] == 9.5
    assert body['feedback'] == 'Excelente trabalho'
    assert body['corrigida_em'] is not None

    # Nota acima do limite da atividade
    resp_invalida = client.put(
        f'/atividades/{atividade.id}/entregas/{aluno.id}/correcao',
        json={'nota': 11.0, 'feedback': 'Acima'},
    )
    assert resp_invalida.status_code == HTTPStatus.UNPROCESSABLE_ENTITY

    # Aluno comum não pode corrigir
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=aluno_uid, email='aluno@episteme.edu.br', e_admin=False
    )
    resp_forbidden = client.put(
        f'/atividades/{atividade.id}/entregas/{aluno.id}/correcao',
        json={'nota': 10.0},
    )
    assert resp_forbidden.status_code == HTTPStatus.FORBIDDEN

    app.dependency_overrides.clear()
