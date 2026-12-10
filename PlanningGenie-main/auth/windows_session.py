# auth/windows_session.py
import getpass
import os
from typing import Optional


class WindowsSessionResolver:
    def __init__(self, allow_override: Optional[bool] = None) -> None:
        if allow_override is None:
            allow_override = os.environ.get("ALLOW_LOGIN_OVERRIDE", "false").lower() == "true"
        self.allow_override = allow_override

    @staticmethod
    def normalize(raw_login: Optional[str]) -> str:
        if not raw_login:
            return ""
        login = raw_login.strip()
        if "\\" in login:
            login = login.split("\\", 1)[1]
        if "@" in login:
            login = login.split("@", 1)[0]
        return login.lower()

    def resolve(self, override_login: Optional[str] = None) -> dict:
        raw_system_user = os.environ.get("USERNAME") or getpass.getuser()
        system_login = self.normalize(raw_system_user)

        if self.allow_override and override_login:
            return {
                "login_windows": self.normalize(override_login),
                "system_login_windows": system_login,
                "auth_mode": "override_dev",
            }

        return {
            "login_windows": system_login,
            "system_login_windows": system_login,
            "auth_mode": "windows_session",
        }