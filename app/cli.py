"""Utilidades de seguridad por línea de comandos.

    python -m app.cli generate-secret   # genera AUTH_SECRET (>= 32 chars)
    python -m app.cli hash-password     # genera ADMIN_PASSWORD_HASH con bcrypt
    python -m app.cli init-db           # crea BD/tablas MySQL y el admin único
"""

import getpass
import secrets
import sys

from app.config import settings


def main() -> None:
    if len(sys.argv) < 2:
        print(__doc__)
        return

    command = sys.argv[1]
    if command == "generate-secret":
        print(secrets.token_urlsafe(32))
    elif command == "hash-password":
        password = getpass.getpass("Contraseña del administrador: ")
        confirm = getpass.getpass("Repite la contraseña: ")
        if password != confirm:
            print("Las contraseñas no coinciden", file=sys.stderr)
            sys.exit(1)
        from app.services.security import hash_password, PasswordError

        try:
            print(hash_password(password))
        except PasswordError as exc:
            print(str(exc), file=sys.stderr)
            sys.exit(1)
    elif command == "init-db":
        from app.services import auth_db

        auth_db.init_db()
        auth_db.bootstrap_admin()
        print(f"Base MySQL '{settings.MYSQL_DATABASE}' lista.")
    else:
        print(f"Comando desconocido: {command}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
