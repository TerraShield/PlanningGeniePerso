# PlanningGénie Gateway (prototype)

Prototype ASP.NET Core/Kestrel + Windows Negotiate + YARP.

## Build prerequisites

- Windows x64 preparation machine.
- .NET 10 SDK.
- Network access to restore NuGet packages.

## Build and self-contained publish

From the repository root:

```powershell
dotnet restore .\deployment\gateway\PlanningGenie.Gateway\PlanningGenie.Gateway.csproj

dotnet build .\deployment\gateway\PlanningGenie.Gateway\PlanningGenie.Gateway.csproj -c Release --no-restore

dotnet publish .\deployment\gateway\PlanningGenie.Gateway\PlanningGenie.Gateway.csproj -c Release -r win-x64 --self-contained true -p:PublishSingleFile=false -o .\deployment\artifacts\gateway\win-x64
```

The .NET runtime is included in the publish output; the .NET SDK is required only on the preparation machine.

## Configuration

The prototype expects a PFX at `config/gateway.pfx` relative to the gateway working directory. Supply the certificate password through a protected environment/configuration provider; do not commit certificates or passwords.

The proxy destination defaults to FastAPI on `http://127.0.0.1:8000/`. FastAPI must bind only to loopback before the gateway is exposed.

### Signed Windows identity assertion (P3.2 prototype)

The gateway and FastAPI must receive the **same random secret**, encoded as Base64, in the environment variable `PLANNINGGENIE_IDENTITY_HMAC_KEY`. The decoded secret must contain at least 32 random bytes. Never put the secret in this repository, appsettings, command-line arguments, logs, or the user-facing network share.

Generate a key on a trusted preparation machine without printing it to a transcript:

```powershell
$keyBytes = New-Object byte[] 32
$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
try { $rng.GetBytes($keyBytes) } finally { $rng.Dispose() }
$env:PLANNINGGENIE_IDENTITY_HMAC_KEY = [Convert]::ToBase64String($keyBytes)
[Array]::Clear($keyBytes, 0, $keyBytes.Length)
Remove-Variable keyBytes, rng
```

Transfer the value to the two service configurations using the organization's approved secret-provisioning method. Do not paste the value into chat or commit it. The gateway reads `PLANNINGGENIE_IDENTITY_HMAC_KEY`; FastAPI reads the same variable when `APP_ENV=production`. Both sides use the audience `planninggenie-api` unless `PLANNINGGENIE_IDENTITY_AUDIENCE` is explicitly set for FastAPI and the matching `PlanningGenieIdentity:Audience` configuration is changed for the gateway.

The gateway removes browser-supplied identity headers and creates a new HMAC-SHA256 assertion only for `POST /api/auth/login`, after Negotiate has authenticated the Windows principal. FastAPI checks the signature, audience, timestamp (60-second clock-skew window), nonce format, and one-time nonce consumption. Consumed nonces are persisted in the application's SQLite database so a process restart does not clear replay protection. The login is normalized using the existing Windows login normalization before mapping to `agents.login_windows`.

The database table `auth_identity_assertion_nonces` is created by the FastAPI application lifespan. Do not remove it during cleanup or migration. Keep the application on one Uvicorn worker unless replay protection is moved to a shared atomic store.

For a local development smoke test, the secret may be placed in the current PowerShell process environment only; do not use `setx` or store it in a repository file. For production, provision it to both service processes using a protected secret source with access restricted to the gateway and FastAPI service identities. A machine-wide environment variable is not an adequate secret store on a multi-user server without appropriate protection.

## Current security boundary — NOT PRODUCTION READY

The signed assertion protocol is now implemented on both sides, but it is not yet qualified for production. The gateway has not yet been compiled after the P3.2 transform, and Kerberos/SPN, browser behavior, certificate deployment, service-account permissions, and Windows Server compatibility have not been tested on the target domain/server. Run the Python security tests and rebuild the gateway before proceeding.

The health endpoint is anonymous. All other gateway routes use the authorization fallback policy. Verify Kerberos/SPN, browser intranet-zone behavior, and NTLM policy on the actual domain/server before deployment.


## Local-only fake Active Directory identity (P3.3 prototype)

The gateway has an explicit test-only authentication mode. It is not enabled by default; the default remains Windows Negotiate.

To enable the fake identity handler, all three conditions are required:

- ASPNETCORE_ENVIRONMENT=Development;
- PLANNINGGENIE_GATEWAY_AUTH_MODE=development;
- PLANNINGGENIE_GATEWAY_ALLOW_DEVELOPMENT_AUTH=true.

The application refuses this mode if either ASPNETCORE_ENVIRONMENT or APP_ENV is Production. The handler also accepts requests only when the TCP peer address is loopback, and only for the fixed test identities CONTOSO\\j.dupont, CONTOSO\\p.martin, CONTOSO\\s.bernard and CONTOSO\\admin_tartenson. The browser supplies the selected test identity in X-PlanningGenie-Development-Login; arbitrary values are rejected. This is intentionally a local simulation, not a security boundary suitable for a shared network.

Example PowerShell for a local process only:

```powershell
$env:ASPNETCORE_ENVIRONMENT = 'Development'
$env:APP_ENV = 'development'
$env:PLANNINGGENIE_GATEWAY_AUTH_MODE = 'development'
$env:PLANNINGGENIE_GATEWAY_ALLOW_DEVELOPMENT_AUTH = 'true'
```

To return to real Windows authentication, remove the two development variables or set PLANNINGGENIE_GATEWAY_AUTH_MODE=negotiate. Never publish a gateway package with development mode enabled.

For an end-to-end gateway/HMAC smoke test, use an isolated test database and a test-only HMAC key shared with FastAPI. FastAPI must select its HMAC provider for this test (currently APP_ENV=production), while the gateway itself runs in the guarded Development authentication mode. Do not expose the test backend or gateway beyond loopback, and never reuse test credentials or keys in a real environment. The existing FastAPI DevelopmentIdentityProvider is a separate local login mechanism and is not the provider used for this gateway/HMAC path.

The fake handler was compiled and published on the Windows 11 preparation machine on 16 December 2026 with .NET 10.0.405, with zero warnings. Local smoke tests confirmed: the application refuses Development authentication when ASPNETCORE_ENVIRONMENT and APP_ENV are Production; it starts in Development with the explicit opt-ins and a temporary HMAC key; `/gateway/health` responds over the temporary HTTPS certificate; the allowed `CONTOSO\\j.dupont` identity reaches the proxy destination (HTTP 502 while FastAPI is stopped), whereas an unknown identity receives HTTP 401. These checks validate the Kestrel authentication gate and proxy attempt, but not yet HMAC verification by a running FastAPI instance, the forwarded Origin contract, non-loopback rejection, or real Negotiate/Kerberos.
