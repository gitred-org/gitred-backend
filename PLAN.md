Plano: FastAPI como BFF do Forgejo (cookie criptografado, sem Redis)
Ideia central

O cookie httpOnly guarda uma sessão criptografada contendo os tokens do Forgejo. O servidor não armazena nada: a cada requisição ele descriptografa o cookie, usa o token e, se precisar renovar, reescreve o cookie.

Arquitetura
Angular  ──cookie httpOnly──►  FastAPI  ──Bearer token──►  Forgejo /api/v1
                                  │
                                  └── OAuth2 (authorize / access_token / refresh)
Estrutura do projeto
app/
  main.py          # cria o app, CORS, registra rotas
  config.py        # variáveis de ambiente (pydantic-settings)
  crypto.py        # criptografar/descriptografar a sessão
  auth.py          # rotas /auth/login, /auth/callback, /auth/logout
  deps.py          # dependência current_session (lê e renova o cookie)
  forgejo.py       # cliente httpx para a API do Forgejo
  routes.py        # endpoints do BFF (/me, /repos, /issues...)
.env
Etapas

1. Configurar o Forgejo
Criar o aplicativo OAuth2 em Configurações → Aplicações, como cliente confidencial, com redirect http://localhost:8000/auth/callback. Guardar client_id e client_secret.

2. Configuração (config.py + .env)
FORGEJO_URL, CLIENT_ID, CLIENT_SECRET, REDIRECT_URI, FRONTEND_URL, COOKIE_KEY (chave Fernet), COOKIE_SECURE (false em localhost, true em produção).

3. Criptografia (crypto.py)
Usar cryptography.fernet.Fernet, que já faz criptografia autenticada (detecta adulteração) e embute timestamp. Duas funções: seal(dict) -> str e open(str) -> dict. A chave é gerada uma vez com Fernet.generate_key() e fica só no ambiente.

4. Fluxo de login (auth.py)

/auth/login: gera state (e opcionalmente PKCE), guarda em cookie curto httpOnly, redireciona ao Forgejo.
/auth/callback: valida o state, troca o code por tokens, chama /api/v1/user, monta a sessão {sub, username, access_token, refresh_token, expires_at}, criptografa, grava no cookie session e redireciona ao Angular.
/auth/logout: apaga o cookie.

5. Dependência de sessão (deps.py)

Lê o cookie e descriptografa; se falhar, responde 401.
Se expires_at estiver próximo, renova com grant_type=refresh_token (usa o client_secret).
Como a renovação muda os tokens, reemite o cookie na resposta.

6. Cliente do Forgejo (forgejo.py)
Função única que recebe a sessão, chama /api/v1/... com Authorization: Bearer, e trata 401 (tenta um refresh e repete uma vez).


8. CORS e cookies (Angular)

Em dev, o ideal é usar o proxy do Angular (proxy.conf.json) para que front e API fiquem na mesma origem, evitando CORS e problemas de SameSite.
Se forem origens diferentes: allow_credentials=True, origem explícita (nunca *), SameSite=None; Secure (exige HTTPS).
No Angular, withCredentials: true nas chamadas HTTP, e um interceptor que redireciona para /auth/login ao receber 401.

9. Segurança

Cookie: httpOnly, secure em produção, SameSite=Lax, max_age coerente.
Validar state sempre; PKCE recomendado.
Proteção CSRF nas rotas de escrita (por exemplo, exigir um header customizado como X-Requested-With, já que o cookie é enviado automaticamente).
Tamanho: o cookie deve ficar abaixo de ~4 KB (access + refresh + metadados costumam caber).
Chave Fernet em variável de ambiente, nunca no repositório; para rotacioná-la, MultiFernet.
Limitações assumidas
Não dá para revogar uma sessão individual antes de expirar (só trocando a chave, que derruba todas).
Cada refresh reescreve o cookie.
Se o usuário revogar o app no Forgejo, a sessão só falha na próxima chamada, e o backend deve responder 401 e limpar o cookie.
Ordem sugerida de execução
Forgejo + .env → 2. crypto.py → 3. login/callback/logout → 4. /me protegida (valida o fluxo inteiro) → 5. refresh automático → 6. demais endpoints → 7. integração com o Angular (proxy, withCredentials, interceptor).