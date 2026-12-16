using System.Globalization;
using System.Security.Cryptography;
using System.Text;
using Microsoft.AspNetCore.Authentication.Negotiate;
using Yarp.ReverseProxy.Transforms;

const string IdentityHeader = "X-PlanningGenie-Identity";
const string TimestampHeader = "X-PlanningGenie-Timestamp";
const string NonceHeader = "X-PlanningGenie-Nonce";
const string SignatureHeader = "X-PlanningGenie-Signature";
const string AudienceHeader = "X-PlanningGenie-Audience";
const string ProtocolVersion = "planninggenie-identity-v1";

var builder = WebApplication.CreateBuilder(args);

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

builder.Services
    .AddAuthentication(NegotiateDefaults.AuthenticationScheme)
    .AddNegotiate();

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

            var timestamp = DateTimeOffset.UtcNow
                .ToUnixTimeSeconds()
                .ToString(CultureInfo.InvariantCulture);
            var nonce = Guid.NewGuid().ToString("N").ToLowerInvariant();
            var signedPayload = string.Join(
                "\n",
                ProtocolVersion,
                identityAudience,
                login,
                timestamp,
                nonce);
            var signature = Convert.ToHexString(
                HMACSHA256.HashData(
                    identityKey,
                    Encoding.UTF8.GetBytes(signedPayload)))
                .ToLowerInvariant();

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
app.UseAuthorization();

app.MapGet("/gateway/health", () => Results.Ok(new { status = "ok" }))
    .AllowAnonymous();

app.MapReverseProxy();

app.Run();

public partial class Program;
