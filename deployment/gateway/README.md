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

## Current security boundary — NOT PRODUCTION READY

This initial prototype authenticates requests using Windows Negotiate and removes client-supplied identity assertion headers before proxying. It deliberately does not yet create a trusted identity assertion. Until the signed assertion verifier and proxy transform are implemented and tested, the existing FastAPI identity provider cannot safely consume the authenticated Windows principal.

The health endpoint is anonymous. All other endpoints use the authorization fallback policy. Verify Kerberos/SPN, browser intranet-zone behavior, and NTLM policy on the actual domain/server before deployment.
