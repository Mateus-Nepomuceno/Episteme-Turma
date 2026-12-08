from http import HTTPStatus
from uuid import uuid4

from tests.conftest import usuario_da
from turma.app import app
from turma.models import Aluno, Professor, Turma
from turma.security import CurrentUser, get_current_user, get_usuario_opcional

CURSO_A = '11111111-1111-1111-1111-111111111111'
CURSO_B = '22222222-2222-2222-2222-222222222222'


def test_listar_alunos_retorna_nome_e_filtra_por_busca_e_ativo(client, session):
    a1 = Aluno(usuario_id=usuario_da('2023108420'), curso_id=CURSO_A, ativo=True)
    a2 = Aluno(usuario_id=usuario_da('2023109999'), curso_id=CURSO_B, ativo=False)
    session.add_all([a1, a2])
    session.commit()

    resp = client.get('/alunos/')
    assert resp.status_code == HTTPStatus.OK
    alunos = resp.json()['alunos']
    assert len(alunos) == 2
    por_mat = {a['matricula_id']: a for a in alunos}
    assert por_mat['2023108420']['nome'] == 'Usuário 2023108420'
    assert por_mat['2023109999']['nome'] == 'Usuário 2023109999'

    resp_busca_mat = client.get('/alunos/', params={'busca': '108420'})
    assert resp_busca_mat.status_code == HTTPStatus.OK
    assert [a['matricula_id'] for a in resp_busca_mat.json()['alunos']] == ['2023108420']

    resp_busca_nome = client.get('/alunos/', params={'busca': 'usuário 2023109999'})
    assert resp_busca_nome.status_code == HTTPStatus.OK
    assert [a['matricula_id'] for a in resp_busca_nome.json()['alunos']] == ['2023109999']

    resp_ativos = client.get('/alunos/', params={'ativo': True})
    assert [a['matricula_id'] for a in resp_ativos.json()['alunos']] == ['2023108420']


def test_patch_aluno_atualiza_ativo_e_curso(client, session):
    aluno = Aluno(usuario_id=usuario_da('2023101111'), curso_id=CURSO_A, ativo=True)
    session.add(aluno)
    session.commit()

    resp = client.patch(f'/alunos/{aluno.id}', json={'ativo': False, 'curso_id': CURSO_B})
    assert resp.status_code == HTTPStatus.OK
    dados = resp.json()
    assert dados['ativo'] is False
    assert dados['curso_id'] == CURSO_B
    assert dados['nome'] == 'Usuário 2023101111'


def test_listar_professores_resolve_nome_e_filtra(client, session):
    p1 = Professor(usuario_id=usuario_da('P1000'), ativo=True, nome=None)
    p2 = Professor(usuario_id=usuario_da('P1001'), ativo=False, nome='Mariana Silva')
    session.add_all([p1, p2])
    session.commit()

    resp = client.get('/professores/')
    assert resp.status_code == HTTPStatus.OK
    por_mat = {p['matricula_id']: p for p in resp.json()['professores']}
    assert por_mat['P1000']['nome'] == 'Usuário P1000'
    assert por_mat['P1001']['nome'] == 'Mariana Silva'

    resp_busca = client.get('/professores/', params={'busca': 'mariana'})
    assert [p['matricula_id'] for p in resp_busca.json()['professores']] == ['P1001']

    resp_ativos = client.get('/professores/', params={'ativo': True})
    assert [p['matricula_id'] for p in resp_ativos.json()['professores']] == ['P1000']


def test_put_e_patch_professor_atualizam_nome_e_status(client, session):
    prof = Professor(usuario_id=usuario_da('P2000'), ativo=True, nome='Nome Antigo')
    session.add(prof)
    session.commit()

    resp_put = client.put(
        f'/professores/{prof.id}',
        json={'matricula_id': 'P2000', 'ativo': True, 'nome': 'Prof. Rafael Oliveira'},
    )
    assert resp_put.status_code == HTTPStatus.OK
    assert resp_put.json()['nome'] == 'Prof. Rafael Oliveira'

    resp_patch = client.patch(
        f'/professores/{prof.id}',
        json={'ativo': False, 'nome': 'Rafael Oliveira'},
    )
    assert resp_patch.status_code == HTTPStatus.OK
    assert resp_patch.json()['ativo'] is False
    assert resp_patch.json()['nome'] == 'Rafael Oliveira'


def test_turma_retorna_nome_de_alunos_e_professor(client, session):
    prof = Professor(usuario_id=usuario_da('P3000'), ativo=True, nome='Prof. Carla')
    aluno = Aluno(usuario_id=usuario_da('2023105555'), curso_id=CURSO_A, ativo=True)
    session.add_all([prof, aluno])
    session.commit()

    turma = Turma(
        nome='Algoritmos A',
        codigo='COMP01',
        materia='Algoritmos',
        curso_id=uuid4(),
        periodo_letivo='2026.2',
        capacidade=30,
        professor_id=prof.id,
        professor=prof,
        alunos=[aluno],
        documentos=[],
        avisos=[],
    )
    session.add(turma)
    session.commit()

    app.dependency_overrides[get_usuario_opcional] = lambda: CurrentUser(
        id=uuid4(), email='admin@teste.com', e_admin=True
    )
    resp = client.get(f'/turmas/{turma.id}')
    app.dependency_overrides.pop(get_usuario_opcional, None)
    assert resp.status_code == HTTPStatus.OK
    dados = resp.json()
    assert dados['professor']['nome'] == 'Prof. Carla'
    assert dados['professor']['matricula_id'] == 'P3000'
    assert len(dados['alunos']) == 1
    assert dados['alunos'][0]['nome'] == 'Usuário 2023105555'
    assert dados['alunos'][0]['matricula_id'] == '2023105555'


def test_upload_e_download_documento_turma(client, session, tmp_path, monkeypatch):
    monkeypatch.setenv('DIRETORIO_ARMAZENAMENTO', str(tmp_path))

    prof = Professor(usuario_id=usuario_da('P4000'), ativo=True, nome='Prof. Docs')
    aluno = Aluno(usuario_id=usuario_da('2023106666'), curso_id=CURSO_A, ativo=True)
    session.add_all([prof, aluno])
    session.commit()

    turma = Turma(
        nome='Redes A',
        codigo='RED01',
        materia='Redes',
        curso_id=uuid4(),
        periodo_letivo='2026.2',
        capacidade=30,
        professor_id=prof.id,
        professor=prof,
        alunos=[aluno],
        documentos=[],
        avisos=[],
    )
    session.add(turma)
    session.commit()

    upload = client.post(
        f'/turmas/{turma.id}/documentos/arquivo',
        files={'arquivo': ('ementa.pdf', b'%PDF-1.4 ementa', 'application/pdf')},
    )
    assert upload.status_code == HTTPStatus.CREATED
    dados = upload.json()
    assert dados['nome'] == 'ementa.pdf'
    assert dados['url'].startswith(f'/turmas/{turma.id}/documentos/arquivo/')
    assert dados['url'] in dados['documentos']

    download = client.get(dados['url'])
    assert download.status_code == HTTPStatus.OK
    assert download.content == b'%PDF-1.4 ementa'

    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=uuid4(), email='estranho@teste.com', e_admin=False
    )
    negado = client.get(dados['url'])
    assert negado.status_code == HTTPStatus.NOT_FOUND
    app.dependency_overrides.clear()


def test_create_aluno_sem_matricula_gera_automaticamente(client):
    r1 = client.post(
        '/alunos/',
        json={'curso_id': CURSO_A, 'nome': 'Ana Clara', 'ativo': True},
    )
    assert r1.status_code == HTTPStatus.CREATED
    d1 = r1.json()
    assert d1['matricula_id']
    assert d1['nome'] == 'Ana Clara'

    r2 = client.post(
        '/alunos/',
        json={'matricula_id': '', 'curso_id': CURSO_A, 'nome': 'Bruno Dias'},
    )
    assert r2.status_code == HTTPStatus.CREATED
    d2 = r2.json()
    assert d2['matricula_id']
    assert d2['matricula_id'] != d1['matricula_id']


def test_create_professor_sem_matricula_gera_automaticamente(client):
    r1 = client.post(
        '/professores/',
        json={'nome': 'Prof. Helena Costa', 'ativo': True},
    )
    assert r1.status_code == HTTPStatus.CREATED
    d1 = r1.json()
    assert d1['matricula_id'].startswith('P')
    assert d1['nome'] == 'Prof. Helena Costa'

    r2 = client.post(
        '/professores/',
        json={'matricula_id': '   ', 'nome': 'Prof. Lucas Lima'},
    )
    assert r2.status_code == HTTPStatus.CREATED
    d2 = r2.json()
    assert d2['matricula_id'].startswith('P')
    assert d2['matricula_id'] != d1['matricula_id']


def test_create_turma_sem_codigo_gera_automaticamente(client):
    curso_id = str(uuid4())
    r1 = client.post(
        '/turmas/',
        json={
            'nome': 'Algoritmos — Turma A',
            'materia': 'Algoritmos',
            'curso_id': curso_id,
            'periodo_letivo': '2026.2',
            'capacidade': 40,
        },
    )
    assert r1.status_code == HTTPStatus.CREATED
    assert r1.json()['codigo'] == 'ALGO0001'

    r2 = client.post(
        '/turmas/',
        json={
            'nome': 'Algoritmos — Turma B',
            'codigo': '',
            'materia': 'Algoritmos',
            'curso_id': curso_id,
            'periodo_letivo': '2026.2',
            'capacidade': 40,
        },
    )
    assert r2.status_code == HTTPStatus.CREATED
    assert r2.json()['codigo'] == 'ALGO0002'
