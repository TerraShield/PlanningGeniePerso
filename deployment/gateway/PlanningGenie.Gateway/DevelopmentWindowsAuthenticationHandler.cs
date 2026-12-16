using System.Security.Claims;
using System.Text;
using Microsoft.AspNetCore.Authentication;
using Microsoft.Extensions.Options;
using System.Text.Encodings.Web;

namespace PlanningGenie.Gateway;

/// <summary>
/// Loopback-only test authentication. Never use as an AD authentication mechanism.
/// </summary>
public sealed class DevelopmentWindowsAuthenticationHandler
    : AuthenticationHandler<AuthenticationSchemeOptions>
{
    public const string SchemeName = "PlanningGenieDevelopment";
    public const string LoginHeader = "X-PlanningGenie-Development-Login";

    private static readonly HashSet<string> AllowedLogins =
        new(StringComparer.OrdinalIgnoreCase)
        {
            @"CONTOSO\j.dupont",
            @"CONTOSO\p.martin",
            @"CONTOSO\s.bernard",
            @"CONTOSO\admin_tartenson"
        };

    public DevelopmentWindowsAuthenticationHandler(
        IOptionsMonitor<AuthenticationSchemeOptions> options,
        ILoggerFactory logger,
        UrlEncoder encoder)
        : base(options, logger, encoder)
    {
    }

    protected override Task<AuthenticateResult> HandleAuthenticateAsync()
    {
        var remoteAddress = Context.Connection.RemoteIpAddress;
        if (remoteAddress is null || !System.Net.IPAddress.IsLoopback(remoteAddress))
        {
            return Task.FromResult(AuthenticateResult.Fail(
                "L'authentification simulée est limitée aux connexions locales."));
        }

        if (!Request.Headers.TryGetValue(LoginHeader, out var values) ||
            values.Count != 1)
        {
            return Task.FromResult(AuthenticateResult.NoResult());
        }

        var login = values[0];
        if (string.IsNullOrWhiteSpace(login) ||
            login.Length > 256 ||
            login != login.Trim() ||
            !AllowedLogins.Contains(login))
        {
            return Task.FromResult(AuthenticateResult.Fail(
                "Identité de test absente ou non autorisée."));
        }

        var claims = new[]
        {
            new Claim(ClaimTypes.NameIdentifier, login),
            new Claim(ClaimTypes.Name, login)
        };
        var identity = new ClaimsIdentity(claims, SchemeName);
        var principal = new ClaimsPrincipal(identity);
        var ticket = new AuthenticationTicket(principal, SchemeName);

        return Task.FromResult(AuthenticateResult.Success(ticket));
    }
}
