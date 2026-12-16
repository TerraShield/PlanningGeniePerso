using System.Security.Cryptography;
using System.Text;

public static class HmacIdentityProtocol
{
    public const string ProtocolVersion = "planninggenie-identity-v1";

    public static string CreateSignature(
        byte[] key,
        string audience,
        string login,
        string timestamp,
        string nonce)
    {
        var payload = string.Join(
            "\n",
            ProtocolVersion,
            audience,
            login,
            timestamp,
            nonce);
        return Convert.ToHexString(
            HMACSHA256.HashData(key, Encoding.UTF8.GetBytes(payload)))
            .ToLowerInvariant();
    }
}
