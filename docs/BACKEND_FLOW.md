# Backend-for-Frontend: arquitetura, autenticação e proxy

Este documento descreve o comportamento encontrado no código do backend. Ele registra a implementação atual; não presume que todas as etapas do plano em `PLAN.md` estejam concluídas.

## Visão geral

O serviço é uma API FastAPI que funciona como Backend-for-Frontend (BFF) para uma instância Forgejo. O navegador autentica o usuário por OAuth2; o backend guarda a sessão OAuth em um cookie cifrado e emite tokens GitRed de curta duração para as chamadas ao namespace `/api`. O backend usa o token OAuth do Forgejo ao encaminhar essas chamadas.

```mermaid
sequenceDiagram
    participant Browser as Navegador / frontend
    participant BFF as FastAPI (GitRed)
    participant Forgejo as Forgejo

    Browser->>BFF: GET /auth/login
    BFF-->>Browser: Redireciona para autorização OAuth + cookie de state
    Browser->>Forgejo: Autoriza GitRed
    Forgejo-->>Browser: Redireciona para /auth/callback?code&state
    Browser->>BFF: GET /auth/callback
    BFF->>Forgejo: Troca code por tokens, consulta /user
    Forgejo-->>BFF: Tokens OAuth e identidade
    BFF-->>Browser: Redireciona ao frontend + cookie de sessão cifrado
    Browser->>BFF: POST /auth/access-token (cookie)
    BFF->>Forgejo: Renova sessão se estiver perto de expirar
    BFF-->>Browser: Bearer GitRed cifrado, válido por 240 s
    Browser->>BFF: /api/... + Authorization: Bearer GitRed
    BFF->>Forgejo: /api/v1/... + Authorization: Bearer OAuth
    Forgejo-->>BFF: Resposta HTTP
    BFF-->>Browser: Status, corpo e cabeçalhos permitidos
```

O cookie `gitred_session` não é enviado ao Forgejo. O proxy remove cookies e a autorização recebida do cliente, e injeta a autorização upstream baseada na sessão contida no Bearer GitRed.

## Componentes e responsabilidades

| Arquivo | Responsabilidade |
| --- | --- |
| [`main.py`](../main.py) | Cria a aplicação FastAPI, configura logging e CORS, registra os roteadores e expõe `/health`. |
| [`src/gitred_backend/config/config.py`](../src/gitred_backend/config/config.py) | Carrega URLs, credenciais OAuth e opções de cookie de variáveis de ambiente ou `.env`. |
| [`src/gitred_backend/crypto.py`](../src/gitred_backend/crypto.py) | Cifra e autentica sessões e tokens GitRed com Fernet; valida tipo e expiração do token GitRed. |
| [`src/gitred_backend/auth/auth.py`](../src/gitred_backend/auth/auth.py) | Inicia OAuth, trata o callback, encerra a sessão local e emite Bearer GitRed. |
| [`src/gitred_backend/deps.py`](../src/gitred_backend/deps.py) | Lê o cookie de sessão e renova tokens OAuth perto da expiração. |
| [`src/gitred_backend/routes.py`](../src/gitred_backend/routes.py) | Valida Bearer GitRed, aplica aliases e encaminha rotas sob `/api`. |
| [`src/gitred_backend/forgejo.py`](../src/gitred_backend/forgejo.py) | Faz chamadas HTTP ao Forgejo, filtra cabeçalhos e traduz respostas. Contém também um cliente JSON auxiliar. |
| [`tests/test_proxy.py`](../tests/test_proxy.py) | Testa aliases, autenticação Bearer, query/body binários e filtragem de alguns cabeçalhos. |

## Fluxo de autenticação

### 1. Início do OAuth

`GET /auth/login` verifica se `CLIENT_ID` está configurado. Em seguida, cria um valor aleatório para `state`, monta a URL de autorização do Forgejo e grava `gitred_oauth_state` em cookie `HttpOnly`, com expiração de 10 minutos. `Secure` e `SameSite` vêm da configuração. A URL base do Forgejo para OAuth é derivada de `FORGEJO_URL`, removendo o sufixo `/api/v1`.

### 2. Callback e sessão local

`GET /auth/callback` exige `code` e `state`, compara o `state` recebido com o cookie usando comparação de tempo constante, e troca o código por tokens OAuth. Depois consulta `/user` no Forgejo para obter a identidade.

O backend monta uma sessão com `sub`, `username`, `access_token`, `refresh_token` e `expires_at`. Ela é cifrada com Fernet e gravada no cookie `gitred_session`, também `HttpOnly`, pelo prazo de 30 dias. O navegador é redirecionado para `FRONTEND_URL`. O cookie de state é removido no caminho de sucesso.

### 3. Leitura e renovação da sessão

`POST /auth/access-token` depende de `current_session`, em `deps.py`:

1. Lê `gitred_session` e descriptografa/valida o conteúdo.
2. Se `expires_at` estiver a até 300 segundos da expiração, chama o endpoint OAuth do Forgejo com `grant_type=refresh_token`.
3. Atualiza access token, refresh token (se o Forgejo devolver um novo) e expiração, e regrava o cookie.
4. Emite um token GitRed cifrado, com `token_type=gitred_access`, a sessão OAuth embutida e validade de 240 segundos.

A resposta do endpoint define `Cache-Control: no-store` e `Pragma: no-cache`. A chave `COOKIE_KEY` precisa ser uma chave Fernet válida; se estiver ausente ou inválida, a falha ocorre em tempo de requisição, não na inicialização.

### 4. Validação do Bearer nas rotas do BFF

As rotas `/api` exigem `Authorization: Bearer <token GitRed>`. `_session_from_bearer` valida o esquema, descriptografa o token e confere tipo, expiração e presença de `access_token` OAuth. A sessão extraída é passada ao proxy.

`POST /auth/logout` apaga os cookies de sessão e state. Não revoga o token OAuth no Forgejo nem os Bearers GitRed já emitidos; estes podem ser usados até sua expiração de quatro minutos.

## Fluxo de encaminhamento ao Forgejo

O roteador em `routes.py` oferece um endpoint de busca específico (`GET /api/users/search`) e uma rota abrangente para `GET`, `HEAD`, `POST`, `PUT`, `PATCH`, `DELETE` e `OPTIONS` em `/api`, `/api/` e `/api/{path}`.

Para chamadas autenticadas, `_proxy_request` valida o Bearer e transforma alguns caminhos exatos:

| Caminho GitRed | Caminho Forgejo |
| --- | --- |
| `/api/me` | `/api/v1/user` |
| `/api/repos` | `/api/v1/user/repos` |
| `/api/repositories/search` | `/api/v1/repos/search` |

O alias `/api/repos` recebe `limit=50` se a query não contiver um `limit`. `/api/users/search` exige `q` não vazio e repassa os demais parâmetros. Nos outros caminhos, os parâmetros repetidos são preservados. Segmentos exatamente iguais a `.` ou `..` são rejeitados com `400`.

`forgejo_proxy_request`, em `forgejo.py`, constrói o endereço sob `FORGEJO_URL`, encaminha método, query e corpo, e usa timeout de 30 segundos. Remove cabeçalhos hop-by-hop, `Authorization`, `Cookie`, `Host` e `Content-Length` da requisição; então injeta `Authorization: Bearer <access_token OAuth>`. Não segue redirecionamentos upstream.

Na resposta, preserva o status e o corpo e remove cabeçalhos hop-by-hop, `Set-Cookie`, `Content-Encoding` e `Content-Length`, além de cabeçalhos nomeados pelo Forgejo em `Connection`. Timeout upstream vira `504`; outros `httpx.RequestError` durante o proxy viram `502`. Respostas HTTP de erro do próprio Forgejo são devolvidas ao cliente com seu status e conteúdo.

`OPTIONS` é respondido com `204` antes da validação de Bearer. O middleware CORS da aplicação permite a origem configurada em `FRONTEND_URL`, credenciais e os métodos/cabeçalhos enumerados em `main.py`.

## Configuração relevante

| Variável | Uso / padrão no código |
| --- | --- |
| `FORGEJO_URL` ou `URL_FORGEJO` | URL base da API; padrão `http://localhost:3000/api/v1`. |
| `CLIENT_ID`, `CLIENT_SECRET` | Credenciais do cliente OAuth. Apenas `CLIENT_ID` é verificado antes de iniciar o login. |
| `REDIRECT_URI` | Callback OAuth; padrão `http://localhost:8000/auth/callback`. Deve coincidir com o cadastro no Forgejo. |
| `FRONTEND_URL` | Destino pós-login e origem CORS; padrão `http://localhost:4200`. |
| `COOKIE_KEY` | Chave Fernet exigida para ler ou gravar cookies/tokens cifrados. |
| `COOKIE_SECURE` | Define o atributo `Secure`; padrão `false`, adequado apenas ao desenvolvimento HTTP local. |
| `COOKIE_SAMESITE` | Atributo `SameSite`; padrão `lax`. |

## Problemas e limitações encontrados

Os níveis abaixo indicam impacto provável; os itens marcados como risco dependem do ambiente ou do uso da API.

### Problemas funcionais

1. **Renovação não está conectada ao proxy genérico (médio).** O caminho usado por `/api` chama `forgejo_proxy_request`, que não trata `401` nem chama `refresh_session`. A renovação automática está em `current_session`, executada pelo endpoint `/auth/access-token`. Existe `forgejo_request` em `forgejo.py` que renova e repete uma chamada após `401`, mas não há chamadas a essa função no roteador. Portanto, uma chamada proxy cujo token Forgejo expirou retorna o `401` do Forgejo; o cliente precisa obter um Bearer GitRed novo e repetir a chamada. Isso também diverge do comportamento descrito em `PLAN.md`.

2. **Falhas de rede e respostas inesperadas no OAuth/refresh não são normalizadas (médio).** O tratamento `502`/`504` está somente em `_proxy_request`. Exceções de rede/timeout nas chamadas de `/auth/callback` ou `refresh_session` não são convertidas para respostas controladas; JSON inválido ou campos ausentes/inválidos podem igualmente resultar em erro `500`. Em `current_session`, apenas falhas expressas como `HTTPException` levam à remoção do cookie.

3. **`forgejo_request` tem contrato limitado e está sem uso (baixo).** A função retorna `None` somente para `204` e tenta decodificar JSON para qualquer outra resposta de sucesso. Assim, respostas vazias, binárias ou métodos como `HEAD` não têm suporte correto por esse helper. Hoje o proxy genérico não usa esse caminho, então é uma fragilidade latente, não o tratamento das rotas atuais.

### Riscos operacionais e de segurança

4. **Cabeçalhos arbitrários são registrados em DEBUG (médio).** `main.py` configura logging global em `DEBUG`, e `forgejo_proxy_request` registra os cabeçalhos recebidos. `Authorization` e `Cookie` são filtrados antes do log, mas valores de cabeçalhos customizados, como chaves próprias da aplicação, podem aparecer nos logs. Evite registrar os valores ou use uma allowlist e reduza o nível em produção.

5. **Corpos inteiros são mantidos em memória (médio, conforme payload).** O proxy lê todo o corpo de entrada e todo o corpo upstream antes de responder, sem streaming nem limite de tamanho explícito. Uploads, downloads ou respostas grandes podem elevar significativamente o consumo de memória e a latência.

6. **A rota abrangente expõe toda a API alcançável pelo token do usuário (risco de escopo).** Qualquer caminho permitido sob `/api` é encaminhado, sem allowlist de endpoints ou restrição por operação. As permissões continuam limitadas pelo token OAuth individual do Forgejo, mas isso amplia a superfície disponível para o frontend. Se o BFF deveria oferecer apenas um subconjunto, falta uma política explícita de caminhos e métodos.

7. **Configuração de produção não é validada na inicialização (operacional).** `COOKIE_KEY` vazia/inválida só falha quando criptografia é usada; `CLIENT_SECRET` e `COOKIE_SECURE` também não são validados. O padrão `COOKIE_SECURE=false` não deve ser usado fora de desenvolvimento HTTP local. É necessário configurar chave Fernet, segredo OAuth e `COOKIE_SECURE=true` quando servido sobre HTTPS.

### Limitações conhecidas e cobertura

- Logout remove cookies locais, mas não revoga tokens emitidos. A validade máxima atual do Bearer GitRed é quatro minutos.
- Os testes existentes cobrem proxies e alguns aliases, mas não cobrem o ciclo completo de OAuth, rotação de refresh token, falha/timeout no Forgejo ou as decisões de log e limite de payload.
- A suíte não pôde ser executada neste ambiente porque a dependência `httpx` não está instalada. Isso não demonstra falha nos testes; é uma limitação de validação do ambiente.

## Recomendações de acompanhamento

1. Decidir se o proxy deve renovar após `401`; se sim, compartilhar um fluxo de retry seguro entre chamadas e definir como a sessão renovada volta ao navegador.
2. Tratar explicitamente timeouts, erros de transporte e payloads inválidos nos endpoints OAuth e de refresh.
3. Remover o log de valores de cabeçalhos e configurar logging de produção sem `DEBUG` global.
4. Definir limites/streaming para corpos grandes e decidir se o BFF precisa de uma allowlist de endpoints.
5. Validar configuração crítica na inicialização e adicionar testes focados para OAuth, refresh e erros upstream.