using System.Net;
using Microsoft.AspNetCore.Authentication.Negotiate;
using Yarp.ReverseProxy.Transforms;

var builder = WebApplication.CreateBuilder(args);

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
            headers.Remove("X-PlanningGenie-Identity");
            headers.Remove("X-PlanningGenie-Timestamp");
            headers.Remove("X-PlanningGenie-Signature");
            headers.Remove("X-PlanningGenie-Nonce");
            headers.Remove("Authorization");
            headers.Remove("X-Remote-User");
            headers.Remove("X-Authenticated-User");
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
