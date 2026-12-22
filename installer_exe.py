"""Entry point for the self-contained Windows installer executable."""
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path


def main():
    payload = Path(getattr(sys, '_MEIPASS', Path(__file__).parent)) / 'SPORTEL-payload.zip'
    with tempfile.TemporaryDirectory(prefix='SPORTEL-install-') as temporary:
        root = Path(temporary).resolve()
        with zipfile.ZipFile(payload) as archive:
            for entry in archive.infolist():
                target = (root / entry.filename).resolve()
                if not target.is_relative_to(root):
                    raise ValueError('Archive d’installation invalide.')
            archive.extractall(root)
        script = root / 'Installer.ps1'
        if not script.is_file():
            raise FileNotFoundError('Script d’installation introuvable.')
        print('Installation de SPORTEL. Garde cette fenêtre ouverte jusqu’à la fin.', flush=True)
        result = subprocess.run(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(script)], cwd=root)
        if result.returncode:
            print('Installation incomplète. Le message ci-dessus indique la cause.', flush=True)
            input('Appuie sur Entrée pour fermer cette fenêtre.')
        return result.returncode


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as error:
        print(f'Installation impossible : {error}', flush=True)
        input('Appuie sur Entrée pour fermer cette fenêtre.')
        sys.exit(1)
