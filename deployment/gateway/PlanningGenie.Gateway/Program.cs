using System.Globalization;
using Microsoft.AspNetCore.Authentication.Negotiate;
using PlanningGenie.Gateway;
using Yarp.ReverseProxy.Transforms;

const string IdentityHeader = "X-PlanningGenie-Identity";
const string TimestampHeader = "X-PlanningGenie-Timestamp";
const string NonceHeader = "X-PlanningGenie-Nonce";
const string SignatureHeader = "X-PlanningGenie-Signature";
const string AudienceHeader = "X-PlanningGenie-Audience";
const string DevelopmentLoginHeader = "X-PlanningGenie-Development-Login";
const string ApiDevelopmentLoginHeader = "X-Planning-Genie-Test-Login";

var builder = WebApplication.CreateBuilder(args);

// Local development uses HTTP on loopback only. Production keeps the HTTPS
// endpoint from appsettings.json unchanged.
if (string.Equals(
    Environment.GetEnvironmentVariable("PLANNINGGENIE_GATEWAY_AUTH_MODE"),
    "development",
    StringComparison.OrdinalIgnoreCase))
{
    builder.Configuration["Kestrel:Endpoints:Https:Url"] = "http://127.0.0.1:8443";
    builder.Configuration["Kestrel:Endpoints:Https:Certificate:Path"] = null;
    builder.Configuration["Kestrel:Endpoints:Https:Certificate:Password"] = null;
}

var encodedIdentityKey = Environment.GetEnvironmentVariable(
    "PLANNINGGENIE_IDENTITY_HMAC_KEY");
if (string.IsNullOrWhiteSpace(encodedIdentityKey))
{
    throw new InvalidOperationException(
        "PLANNINGGENIE_IDENTITY_HMAC_KEY doit être configurée.");
}

byte[] identityKey;
try
{
    identityKey = Convert.FromBase64String(encodedIdentityKey);
}
catch (FormatException exception)
{
    throw new InvalidOperationException(
        "PLANNINGGENIE_IDENTITY_HMAC_KEY doit être une clé Base64 valide.",
        exception);
}

if (identityKey.Length < 32)
{
    throw new InvalidOperationException(
        "La clé HMAC PlanningGénie doit contenir au moins 32 octets.");
}

var identityAudience = builder.Configuration[
    "PlanningGenieIdentity:Audience"] ?? "planninggenie-api";
if (string.IsNullOrWhiteSpace(identityAudience) ||
    identityAudience.Length > 128 ||
    identityAudience.Any(character =>
        !(char.IsAsciiLetterOrDigit(character) ||
          character == '.' || character == '_' || character == '-')))
{
    throw new InvalidOperationException(
        "L'audience d'identité PlanningGénie est invalide.");
}

var gatewayAuthMode = Environment.GetEnvironmentVariable(
    "PLANNINGGENIE_GATEWAY_AUTH_MODE")?.Trim().ToLowerInvariant() ?? "negotiate";
var aspnetEnvironment = builder.Environment.EnvironmentName;
var appEnvironment = Environment.GetEnvironmentVariable("APP_ENV")?.Trim();

var productionRequested =
    string.Equals(aspnetEnvironment, Environments.Production, StringComparison.OrdinalIgnoreCase) ||
    string.Equals(appEnvironment, "production", StringComparison.OrdinalIgnoreCase);

if (gatewayAuthMode == "development")
{
    var explicitOptIn = string.Equals(
        Environment.GetEnvironmentVariable("PLANNINGGENIE_GATEWAY_ALLOW_DEVELOPMENT_AUTH"),
        "true",
        StringComparison.OrdinalIgnoreCase);

    if (productionRequested ||
        !string.Equals(aspnetEnvironment, Environments.Development, StringComparison.OrdinalIgnoreCase) ||
        !explicitOptIn)
    {
        throw new InvalidOperationException(
            "L'authentification simulée exige ASPNETCORE_ENVIRONMENT=Development, " +
            "PLANNINGGENIE_GATEWAY_ALLOW_DEVELOPMENT_AUTH=true et un environnement non-production.");
    }

    builder.Services
        .AddAuthentication(DevelopmentWindowsAuthenticationHandler.SchemeName)
        .AddScheme<Microsoft.AspNetCore.Authentication.AuthenticationSchemeOptions,
            DevelopmentWindowsAuthenticationHandler>(
            DevelopmentWindowsAuthenticationHandler.SchemeName,
            _ => { });
}
else if (gatewayAuthMode == "negotiate")
{
    builder.Services
        .AddAuthentication(NegotiateDefaults.AuthenticationScheme)
        .AddNegotiate();
}
else
{
    throw new InvalidOperationException(
        "PLANNINGGENIE_GATEWAY_AUTH_MODE doit être 'negotiate' ou 'development'.");
}

builder.Services.AddAuthorization(options =>
{
    options.FallbackPolicy = options.DefaultPolicy;
});

builder.Services
    .AddReverseProxy()
    .LoadFromConfig(builder.Configuration.GetSection("ReverseProxy"))
    .AddTransforms(transformBuilder =>
    {
        transformBuilder.AddRequestTransform(transformContext =>
        {
            var headers = transformContext.ProxyRequest.Headers;

            // Never forward identity assertions or Authorization supplied by
            // the browser. The trusted assertion is recreated below, only
            // after ASP.NET Core has authenticated the Windows principal.
            headers.Remove(IdentityHeader);
            headers.Remove(TimestampHeader);
            headers.Remove(NonceHeader);
            headers.Remove(SignatureHeader);
            headers.Remove(AudienceHeader);
            headers.Remove("Authorization");
            headers.Remove("X-Remote-User");
            headers.Remove("X-Authenticated-User");
            headers.Remove(DevelopmentWindowsAuthenticationHandler.LoginHeader);
            headers.Remove(ApiDevelopmentLoginHeader);

            var request = transformContext.HttpContext.Request;
            if (!HttpMethods.IsPost(request.Method) ||
                request.Path.Value != "/api/auth/login")
            {
                return ValueTask.CompletedTask;
            }

            var principal = transformContext.HttpContext.User;
            var identity = principal.Identity;
            if (identity?.IsAuthenticated != true ||
                string.IsNullOrWhiteSpace(identity.Name))
            {
                throw new InvalidOperationException(
                    "Aucune identité Windows authentifiée à transmettre.");
            }

            var login = identity.Name;
            if (login.Length > 256 ||
                login != login.Trim() ||
                login.Any(character => !char.IsAscii(character) || char.IsControl(character)))
            {
                throw new InvalidOperationException(
                    "Le nom de compte Windows authentifié est invalide.");
            }

            if (gatewayAuthMode == "development")
            {
                // FastAPI's development provider accepts only its own fixed
                // test identities, and only from this loopback Gateway.
                // Strip the optional AD-style domain prefix to match its seed logins.
                var separator = login.LastIndexOf('\\\\');
                var developmentLogin = separator >= 0 ? login[(separator + 1)..] : login;
                headers.TryAddWithoutValidation(ApiDevelopmentLoginHeader, developmentLogin);
                return ValueTask.CompletedTask;
            }

            var timestamp = DateTimeOffset.UtcNow
                .ToUnixTimeSeconds()
                .ToString(CultureInfo.InvariantCulture);
            var nonce = Guid.NewGuid().ToString("N").ToLowerInvariant();
            var signature = HmacIdentityProtocol.CreateSignature(
                identityKey,
                identityAudience,
                login,
                timestamp,
                nonce);

            headers.TryAddWithoutValidation(IdentityHeader, login);
            headers.TryAddWithoutValidation(TimestampHeader, timestamp);
            headers.TryAddWithoutValidation(NonceHeader, nonce);
            headers.TryAddWithoutValidation(SignatureHeader, signature);
            headers.TryAddWithoutValidation(AudienceHeader, identityAudience);

            return ValueTask.CompletedTask;
        });
    });

var app = builder.Build();

app.UseAuthentication();

// Windows authentication is required for the initial login only. Subsequent
// API requests are authenticated by FastAPI using the PlanningGenie session
// cookie, so they must be allowed through the gateway without a new Negotiate
// challenge.
app.Use(async (context, next) =>
{
    if (HttpMethods.IsPost(context.Request.Method) &&
        context.Request.Path.Value == "/api/auth/login" &&
        context.User.Identity?.IsAuthenticated != true)
    {
        context.Response.StatusCode = StatusCodes.Status401Unauthorized;
        return;
    }

    await next();
});

app.UseAuthorization();

app.MapGet("/gateway/health", () => Results.Ok(new { status = "ok" }))
    .AllowAnonymous();

// FastAPI remains responsible for application-session and role checks.
// The login-only middleware above still requires an authenticated Windows
// principal before the proxy can create an HMAC identity assertion.
app.MapReverseProxy().AllowAnonymous();

app.Run();

public partial class Program;
