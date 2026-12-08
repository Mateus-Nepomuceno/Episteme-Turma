# Episteme — Serviço de Turma

Microsserviço responsável pela gestão de alunos, professores, turmas, horários e ambiente da turma virtual (módulos, materiais com upload/download, atividades e entregas, avaliações e notas, chamadas de frequência, desempenho, avisos, trancamento e encerramento) no ecossistema **Episteme**.

## Stack

- **Python** `>= 3.12`
- **FastAPI** + **Pydantic / pydantic-settings**
- **SQLAlchemy** + **Alembic**
- **PostgreSQL** (`psycopg[binary]`) — compatível com SQLite em testes
- **PyJWT** + **HTTPX**
- **Poetry** (gerenciamento de dependências e ambiente virtual)
- **Pytest**, **Ruff** e **Typos** (testes e qualidade)

## Relações com outros serviços

- **Episteme-Identidade** (`:9000`): emite os tokens JWT validados aqui e fornece dados de usuário (nome/matrícula) via endpoints internos, mantidos em cache local (`usuarios_cache`).
- **Episteme-Academico** (`:9002`): consulta `GET /cursos/{id}` ao cadastrar ou atualizar alunos e consome dados de alunos, ofertas de turmas, notas, frequência, atividades e horários deste serviço.

## Pré-requisitos e instalação

- Python `>= 3.12`
- Poetry instalado
- Banco PostgreSQL acessível (ou SQLite para desenvolvimento rápido)

```bash
poetry install
```

## Variáveis de ambiente

Crie um arquivo `.env` na raiz do repositório (não versionado; já consta no `.gitignore`) com base em `turma/settings.py`:

| Variável | Obrigatória | Descrição |
|---|---|---|
| `DATABASE_URL` | Sim | String de conexão SQLAlchemy (ex.: `postgresql+psycopg://usuario:senha@localhost:5432/episteme`). |
| `DATABASE_SCHEMA` | Não | Schema opcional no PostgreSQL (padrão vazio). |
| `SECRET_KEY` | Sim | Chave de validação do JWT. Deve ser idêntica à do `Episteme-Identidade`. |
| `ALGORITHM` | Sim | Algoritmo JWT (ex.: `HS256`). |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Sim | Validade do token em minutos. |
| `IDENTIDADE_API_URL` | Não | URL base do `Episteme-Identidade` (ex.: `http://127.0.0.1:9000`; padrão no código: `http://localhost:8000`). |
| `ACADEMICO_API_URL` | Não | URL base do `Episteme-Academico` (ex.: `http://127.0.0.1:9002`). Necessária para validar cursos ao criar/editar alunos. |
| `DIRETORIO_ARMAZENAMENTO` | Não | Diretório local para arquivos enviados em materiais e entregas (padrão: `armazenamento`). |
| `CORS_ORIGINS` | Não | Origens permitidas separadas por vírgula (padrão: `http://localhost:5173`). |

## Migrações e carga inicial

As migrações Alembic ficam em `migrations/versions`.

```bash
# Aplicar migrações pendentes
poetry run alembic upgrade head

# Gerar nova migração após alterar modelos
poetry run alembic revision --autogenerate -m "descrição da mudança"

# Popular dados iniciais de desenvolvimento (opcional)
poetry run python -m turma.seed
```

## Execução local

Porta padrão do serviço no ecossistema Episteme: **`9001`**.

```bash
poetry run fastapi dev turma/app.py --port 9001
```

- Health check: `GET http://127.0.0.1:9001/`
- Documentação interativa (Swagger / OpenAPI): `http://127.0.0.1:9001/docs`

## Módulos e rotas principais

Regras de acesso: **Público**, **Autenticado** (JWT válido), **Dono ou Admin**, **Docente da turma ou Admin** e **Admin** (`e_admin=true`).

| Módulo / Router | Prefixos / Rotas principais | Responsabilidade |
|---|---|---|
| `alunos` | `GET/POST /alunos/`, `GET/PUT/DELETE /alunos/{aluno_id}`, `GET /alunos/usuario_id/{id}`, `GET /alunos/matricula_id/{mat}`, `GET /alunos/me/avisos` | Cadastro de alunos (com validação de curso no Acadêmico) e avisos consolidados do aluno. |
| `professores` | `GET/POST /professores/`, `GET/PUT/DELETE /professores/{professor_id}` | Gestão de docentes vinculados a usuários do serviço de Identidade. |
| `turmas` | `GET/POST /turmas/`, `GET/PUT/DELETE /turmas/{turma_id}`, `GET /turmas/ofertas`, `GET /turmas/aluno/{aluno_id}` | Gestão de turmas, ofertas com cálculo de vagas disponíveis e turmas do aluno. |
| `horarios` | `POST /horarios/`, `GET /horarios/aluno/{aluno_id}`, `GET /horarios/professor/{professor_id}`, `PUT/DELETE /horarios/{horario_id}` | Grade de horários com detecção de conflito por turma, professor e local. |
| `modulos` | Rotas em `/turmas/{turma_id}/modulos` e `/modulos/{modulo_id}` | Estruturação de módulos da turma virtual, publicação e controle de acesso de materiais. |
| `materiais` | `POST /modulos/{modulo_id}/materiais/arquivo`, `GET /materiais/{material_id}/arquivo` | Upload (até 25 MB) e download autenticado de materiais de aula. |
| `atividades` | Rotas em `/turmas/{turma_id}/atividades` e `/atividades/{atividade_id}/*` | Criação de atividades avaliativas/práticas e registro de entregas dos alunos. |
| `avaliacoes` | Rotas em `/turmas/{turma_id}/avaliacoes` e `/avaliacoes/{avaliacao_id}/notas/*` | Cadastro de avaliações com peso e lançamento/consulta de notas. |
| `frequencia` | Rotas em `/turmas/{turma_id}/chamadas` e consulta de frequência do aluno | Registro de chamadas de presença por data e apuração de percentual de frequência. |
| `desempenho` | Consulta de desempenho consolidado do aluno na turma | Cálculo de média, frequência, progresso e situação final na disciplina. |
| `avisos` | Rotas em `/turmas/{turma_id}/avisos` | Publicação e remoção de avisos específicos da turma. |
| `trancamento` | Trancamento de disciplina pelo aluno | Registro de trancamento de matrícula na turma. |
| `encerramento` | Encerramento de turma pelo docente/admin | Fechamento da turma com consolidação de nota final, frequência final e situação. |

## Testes e qualidade

```bash
poetry run pytest
poetry run ruff check
```
