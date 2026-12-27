"""What Vercel runs: the mesh server alone, with its record in the hosted database."""

from modules.data_guardian.log_sanitizer import install_log_sanitizer
from src.mesh.database import DATABASE_URL_VARIABLE, hosted_url
from src.servers.mesh_server import create_app

if not hosted_url():
    raise RuntimeError(f"Set {DATABASE_URL_VARIABLE}. Vercel keeps no files, so messages would be lost without it.")

install_log_sanitizer()
app = create_app()
