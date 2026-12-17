using System.ComponentModel;
using System.Runtime.InteropServices;
using System.Security.Principal;

namespace PlanningGenie.SessionAgent;

internal static class Program
{
    private const string MutexName = @"Global\PlanningGenie.SessionAgent.Leader";
    private const int PollMilliseconds = 2000;
    private const uint MutexModifyState = 0x0001;
    private const uint Synchronize = 0x00100000;
    private const uint WaitObject0 = 0x00000000;
    private const uint WaitAbandoned = 0x00000080;
    private const uint WaitTimeout = 0x00000102;
    private const int WtsUserName = 5;

    private static int Main(string[] args)
    {
        if (!OperatingSystem.IsWindows())
        {
            Console.Error.WriteLine("This prototype only runs on Windows.");
            return 2;
        }

        string? operatorSid = GetOption(args, "--operator-sid");
        string? operatorGroup = GetOption(args, "--operator-group");
        if (!string.IsNullOrWhiteSpace(operatorSid) && !string.IsNullOrWhiteSpace(operatorGroup))
        {
            Console.Error.WriteLine("Specify either --operator-group or --operator-sid, not both.");
            return 2;
        }

        if (!string.IsNullOrWhiteSpace(operatorGroup))
        {
            try
            {
                operatorSid = ResolveAccountSid(operatorGroup);
                Console.WriteLine($"Authorized operator group: {operatorGroup} ({operatorSid})");
            }
            catch (IdentityNotMappedException ex)
            {
                Console.Error.WriteLine($"Cannot resolve Windows group '{operatorGroup}' to a SID on this computer/domain: {ex.Message}");
                return 2;
            }
            catch (SystemException ex)
            {
                Console.Error.WriteLine($"Cannot resolve Windows group '{operatorGroup}': {ex.Message}");
                return 2;
            }
        }

        if (string.IsNullOrWhiteSpace(operatorSid) || !IsSid(operatorSid))
        {
            Console.Error.WriteLine("Usage: PlanningGenie.SessionAgent.exe --operator-group \"DOMAIN\\Group\"");
            Console.Error.WriteLine("   or: PlanningGenie.SessionAgent.exe --operator-sid S-1-5-21-...");
            Console.Error.WriteLine("Supply the explicitly authorized AD or local Windows security group.");
            return 2;
        }

        using var stop = new ManualResetEvent(false);
        Console.CancelKeyPress += (_, e) =>
        {
            e.Cancel = true;
            stop.Set();
        };

        IntPtr mutex = IntPtr.Zero;
        bool ownsMutex = false;
        string? lastWtsError = null;

        try
        {
            mutex = CreateOrOpenMutex(operatorSid);
            Console.WriteLine($"Agent started. PID={Environment.ProcessId}; SessionId={ProcessSessionId()}");
            Console.WriteLine($"Election object: {MutexName}");

            while (!stop.WaitOne(0))
            {
                if (!ownsMutex)
                {
                    uint wait = Native.WaitForSingleObject(mutex, 0);
                    if (wait is WaitObject0 or WaitAbandoned)
                    {
                        ownsMutex = true;
                        Console.WriteLine(wait == WaitAbandoned
                            ? "LEADER: previous owner exited unexpectedly; lock recovered."
                            : "LEADER: election lock acquired.");
                    }
                    else if (wait != WaitTimeout)
                    {
                        throw new Win32Exception(Marshal.GetLastWin32Error(),
                            $"WaitForSingleObject returned 0x{wait:X8}.");
                    }
                }

                if (ownsMutex)
                {
                    try
                    {
                        IReadOnlyList<WtsSession> sessions = EnumerateUserSessions();
                        if (lastWtsError is not null)
                        {
                            Console.WriteLine("WTS: session enumeration recovered.");
                            lastWtsError = null;
                        }

                        Console.WriteLine($"LEADER: {sessions.Count} user session(s): " +
                            string.Join(", ", sessions.Select(s => $"{s.Id}:{s.UserName}[{s.State}]")));
                    }
                    catch (Win32Exception ex)
                    {
                        string currentError = $"{ex.NativeErrorCode}: {ex.Message}";
                        if (!string.Equals(lastWtsError, currentError, StringComparison.Ordinal))
                        {
                            Console.Error.WriteLine(
                                $"WTS WARNING: session state is unknown; retaining leadership and retrying. {currentError}");
                            lastWtsError = currentError;
                        }
                    }
                }

                stop.WaitOne(PollMilliseconds);
            }

            return 0;
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine($"SessionAgent failure: {ex}");
            return 1;
        }
        finally
        {
            if (ownsMutex && mutex != IntPtr.Zero && !Native.ReleaseMutex(mutex))
            {
                int error = Marshal.GetLastWin32Error();
                Console.Error.WriteLine(
                    $"WARNING: ReleaseMutex failed ({error}). Closing the handle; Windows will release ownership when the handle is closed.");
            }

            if (mutex != IntPtr.Zero && !Native.CloseHandle(mutex))
                Console.Error.WriteLine($"WARNING: CloseHandle failed ({Marshal.GetLastWin32Error()}).");

            Console.WriteLine("Agent stopped.");
        }
    }

    private static IntPtr CreateOrOpenMutex(string operatorSid)
    {
        // Only SYSTEM, local Administrators and the explicitly authorized group
        // can access the cross-session election object.
        string sddl = $"D:P(A;;GA;;;SY)(A;;GA;;;BA)(A;;0x{(MutexModifyState | Synchronize):X8};;;{operatorSid})";
        if (!Native.ConvertStringSecurityDescriptorToSecurityDescriptor(
                sddl, 1, out IntPtr descriptor, out _))
            throw new Win32Exception(Marshal.GetLastWin32Error(),
                "Cannot create the mutex security descriptor.");

        try
        {
            var attributes = new SecurityAttributes
            {
                Length = Marshal.SizeOf<SecurityAttributes>(),
                SecurityDescriptor = descriptor,
                InheritHandle = false
            };

            IntPtr handle = Native.CreateMutexEx(ref attributes, MutexName,
                0, MutexModifyState | Synchronize);
            if (handle == IntPtr.Zero)
                throw new Win32Exception(Marshal.GetLastWin32Error(),
                    "Cannot create/open the global election mutex.");
            return handle;
        }
        finally
        {
            Native.LocalFree(descriptor);
        }
    }

    private static IReadOnlyList<WtsSession> EnumerateUserSessions()
    {
        if (!Native.WTSEnumerateSessions(IntPtr.Zero, 0, 1, out IntPtr buffer, out int count))
            throw new Win32Exception(Marshal.GetLastWin32Error(), "WTSEnumerateSessions failed.");

        var sessions = new List<WtsSession>();
        try
        {
            int size = Marshal.SizeOf<WtsSessionInfo>();
            for (int i = 0; i < count; i++)
            {
                var info = Marshal.PtrToStructure<WtsSessionInfo>(IntPtr.Add(buffer, i * size));
                if (info.SessionId == 0)
                    continue;

                // A successful query with an empty username means that this WTS
                // session currently has no associated interactive user. A failed
                // query is different: the complete snapshot is unknown and must
                // not be interpreted as a logoff or an empty session list.
                string user = QuerySessionString(info.SessionId, WtsUserName);
                if (!string.IsNullOrWhiteSpace(user))
                    sessions.Add(new WtsSession(info.SessionId, user, info.State.ToString()));
            }
        }
        finally
        {
            Native.WTSFreeMemory(buffer);
        }

        return sessions;
    }

    private static string QuerySessionString(int sessionId, int infoClass)
    {
        if (!Native.WTSQuerySessionInformation(IntPtr.Zero, sessionId, infoClass,
                out IntPtr buffer, out int bytes))
            throw new Win32Exception(Marshal.GetLastWin32Error(),
                $"WTSQuerySessionInformation failed for session {sessionId} (class {infoClass}).");

        try
        {
            return bytes > 1 ? Marshal.PtrToStringUni(buffer) ?? string.Empty : string.Empty;
        }
        finally
        {
            Native.WTSFreeMemory(buffer);
        }
    }

    private static int ProcessSessionId()
    {
        return Native.ProcessIdToSessionId((uint)Environment.ProcessId, out uint id) ? (int)id : -1;
    }

    private static string ResolveAccountSid(string accountName)
    {
        // Well-known BUILTIN aliases can be localized on Windows. Accept the
        // invariant English spelling for the built-in Users group explicitly.
        if (string.Equals(accountName, @"BUILTIN\Users", StringComparison.OrdinalIgnoreCase))
            return "S-1-5-32-545";

        var account = new NTAccount(accountName);
        return account.Translate(typeof(SecurityIdentifier)).Value;
    }

    private static bool IsSid(string value)
    {
        try { _ = new SecurityIdentifier(value); return true; }
        catch (ArgumentException) { return false; }
    }

    private static string? GetOption(string[] args, string name)
    {
        for (int i = 0; i < args.Length - 1; i++)
            if (string.Equals(args[i], name, StringComparison.OrdinalIgnoreCase))
                return args[i + 1];
        return null;
    }

    private sealed record WtsSession(int Id, string UserName, string State);

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct WtsSessionInfo
    {
        public int SessionId;
        public IntPtr WinStationName;
        public WtsConnectState State;
    }

    private enum WtsConnectState
    {
        Active, Connected, ConnectQuery, Shadow, Disconnected,
        Idle, Listen, Reset, Down, Init
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct SecurityAttributes
    {
        public int Length;
        public IntPtr SecurityDescriptor;
        [MarshalAs(UnmanagedType.Bool)] public bool InheritHandle;
    }

    private static class Native
    {
        [DllImport("kernel32.dll", EntryPoint = "CreateMutexExW", CharSet = CharSet.Unicode, SetLastError = true)]
        internal static extern IntPtr CreateMutexEx(ref SecurityAttributes attributes,
            string name, uint flags, uint desiredAccess);

        [DllImport("kernel32.dll", SetLastError = true)]
        internal static extern uint WaitForSingleObject(IntPtr handle, uint milliseconds);

        [DllImport("kernel32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        internal static extern bool ReleaseMutex(IntPtr handle);

        [DllImport("kernel32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        internal static extern bool CloseHandle(IntPtr handle);

        [DllImport("advapi32.dll", EntryPoint = "ConvertStringSecurityDescriptorToSecurityDescriptorW",
            CharSet = CharSet.Unicode, SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        internal static extern bool ConvertStringSecurityDescriptorToSecurityDescriptor(
            string sddl, uint revision, out IntPtr descriptor, out uint size);

        [DllImport("kernel32.dll", SetLastError = true)]
        internal static extern IntPtr LocalFree(IntPtr memory);

        [DllImport("wtsapi32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        internal static extern bool WTSEnumerateSessions(IntPtr server, int reserved,
            int version, out IntPtr sessions, out int count);

        [DllImport("wtsapi32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
        [return: MarshalAs(UnmanagedType.Bool)]
        internal static extern bool WTSQuerySessionInformation(IntPtr server, int sessionId,
            int infoClass, out IntPtr buffer, out int bytesReturned);

        [DllImport("wtsapi32.dll")]
        internal static extern void WTSFreeMemory(IntPtr memory);

        [DllImport("kernel32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        internal static extern bool ProcessIdToSessionId(uint processId, out uint sessionId);
    }
}
