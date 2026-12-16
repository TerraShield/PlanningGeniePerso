using System.Text.Json;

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
    string KeyBase64,
    string Audience,
    string Login,
    string Timestamp,
    string Nonce,
    string ExpectedSignature);
