# Autenticação da API

Após concluir o login em `/auth/login` e `/auth/callback`, o backend mantém a sessão OAuth em um cookie `HttpOnly`. Para chamar a API, obtenha um token GitRed com `POST /auth/access-token`, incluindo esse cookie. O endpoint requer uma sessão válida e responde com `Cache-Control: no-store`.

```json
{
	"access_token": "<token-opaco>",
	"token_type": "Bearer",
	"expires_in": 240
}
```

Use o token nas chamadas privadas sob `/api`:

```http
Authorization: Bearer <token-opaco>
```

O token GitRed é cifrado e autenticado com a chave Fernet configurada em `COOKIE_KEY`, expira em quatro minutos e contém a sessão necessária para o backend chamar o Forgejo. Ele não é o token bruto do Forgejo e não deve ser registrado em logs, URLs ou ferramentas de analytics. O backend também não repassa cookies do Forgejo.

Como é um token bearer, qualquer pessoa que o obtenha pode usá-lo até expirar. Mantenha-o somente em memória no frontend, use HTTPS fora do desenvolvimento local e evite armazenamento em `localStorage`. O cookie de sessão continua sendo necessário para solicitar um novo token; depois da expiração, solicite outro token e repita a chamada. O logout remove o cookie, mas não revoga tokens já emitidos: eles permanecem utilizáveis por, no máximo, quatro minutos. A rotação de `COOKIE_KEY` invalida tanto cookies quanto tokens existentes.

As rotas públicas continuam sendo `/auth/login`, `/auth/callback`, `/auth/logout` e `/health`. O preflight CORS `OPTIONS` não exige autenticação; as outras chamadas cobertas por `/api` exigem um Bearer GitRed válido.
