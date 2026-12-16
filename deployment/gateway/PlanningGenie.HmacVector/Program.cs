using System.Text.Json;
using System.Text.Json.Serialization;

if (args.Length != 1)
{
    Console.Error.WriteLine("Usage: PlanningGenie.HmacVector <path-to-vector.json>");
    return 2;
}

var vector = JsonSerializer.Deserialize<HmacVector>(
    File.ReadAllText(args[0]),
    new JsonSerializerOptions { PropertyNameCaseInsensitive = true });

if (vector is null)
{
    Console.Error.WriteLine("Vecteur HMAC invalide.");
    return 2;
}

var key = Convert.FromBase64String(vector.KeyBase64);
var actual = HmacIdentityProtocol.CreateSignature(
    key,
    vector.Audience,
    vector.Login,
    vector.Timestamp,
    vector.Nonce);

Console.WriteLine($"Signature C# : {actual}");
if (!string.Equals(actual, vector.ExpectedSignature, StringComparison.Ordinal))
{
    Console.Error.WriteLine($"Signature attendue : {vector.ExpectedSignature}");
    return 1;
}

Console.WriteLine("Vecteur HMAC commun validé côté C#.");
return 0;

internal sealed record HmacVector(
    [property: JsonPropertyName("key_base64")] string KeyBase64,
    [property: JsonPropertyName("audience")] string Audience,
    [property: JsonPropertyName("login")] string Login,
    [property: JsonPropertyName("timestamp")] string Timestamp,
    [property: JsonPropertyName("nonce")] string Nonce,
    [property: JsonPropertyName("expected_signature")] string ExpectedSignature);
