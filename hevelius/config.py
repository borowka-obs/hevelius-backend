import copy
import os
import yaml
from pathlib import Path

loaded_config = None

# Default configuration
DEFAULT_CONFIG = {
    'database': {
        'type': 'pgsql',
        'user': 'hevelius',
        'database': 'hevelius',
        'host': 'localhost',
        'port': 5432,
        'password': '',
    },
    'paths': {
        'repo-path': '/mnt/volume1/astro',
        'backup-path': '/mnt/volume1/astro/backup',
    },
    'jwt': {
        'secret-key': None,
    },
    'web': {
        'base-url': 'http://localhost:3000',
    },
    'smtp': {
        'host': None,
        'port': 587,
        'username': None,
        'password': None,
        'use-tls': True,
        'from-addr': 'noreply@hevelius.local',
    },
    'logs': {
        'path': '/var/log/hevelius',
    },
}


def load_config(return_metadata=False):
    """
    Load configuration from environment variables with fallback to config files.
    Priority: env vars > config.yml > config.yml.example > defaults
    """
    # global loaded_config
    # if loaded_config:
    #     return loaded_config.copy()

    # Deep copy: DEFAULT_CONFIG's nested dicts must never be mutated in place,
    # or an env var override picked up in one call would leak into every
    # later load_config() call in this process, even after the env var is
    # unset (a shallow .copy() only copies the top-level section keys).
    config_dict = copy.deepcopy(DEFAULT_CONFIG)
    metadata = {
        'base_source': 'defaults',
        'base_config_path': None,
        'environment_overrides': [],
    }

    # Try loading from config files
    config_paths = [
        Path(__file__).parent / 'hevelius.yaml',
    ]

    for config_path in config_paths:
        if config_path.exists():
            with open(config_path) as f:
                file_config = yaml.safe_load(f)
                if file_config:
                    config_dict.update(file_config)
                    metadata['base_source'] = 'file'
                    metadata['base_config_path'] = str(config_path.resolve())
            break

    # Environment variables override file config
    env_mapping = {
        'HEVELIUS_DB_TYPE': ('database', 'type'),
        'HEVELIUS_DB_USER': ('database', 'user'),
        'HEVELIUS_DB_NAME': ('database', 'database'),
        'HEVELIUS_DB_HOST': ('database', 'host'),
        'HEVELIUS_DB_PORT': ('database', 'port'),
        'HEVELIUS_DB_PASSWORD': ('database', 'password'),
        'HEVELIUS_REPO_PATH': ('paths', 'repo-path'),
        'HEVELIUS_BACKUP_PATH': ('paths', 'backup-path'),
        'HEVELIUS_CATALOG_PATH': ('paths', 'catalog-path'),
        'JWT_SECRET_KEY': ('jwt', 'secret-key'),
        'HEVELIUS_WEB_BASE_URL': ('web', 'base-url'),
        'HEVELIUS_SMTP_HOST': ('smtp', 'host'),
        'HEVELIUS_SMTP_PORT': ('smtp', 'port'),
        'HEVELIUS_SMTP_USERNAME': ('smtp', 'username'),
        'HEVELIUS_SMTP_PASSWORD': ('smtp', 'password'),
        'HEVELIUS_SMTP_FROM': ('smtp', 'from-addr'),
        'HEVELIUS_LOG_PATH': ('logs', 'path'),
    }

    for env_var, (section, key) in env_mapping.items():
        if os.getenv(env_var):
            if section not in config_dict:
                config_dict[section] = {}
            config_dict[section][key] = os.getenv(env_var)
            metadata['environment_overrides'].append(env_var)

    # loaded_config = config_dict

    if return_metadata:
        return config_dict.copy(), metadata

    return config_dict.copy()


def config_db_get(cfg=None):
    """
    Returns a dictionary with database connection parameters, with defaults filled in.
    """

    if cfg is None:
        cfg = {}

    loaded_config = load_config()

    if loaded_config is None or 'database' not in loaded_config:
        raise Exception("Database configuration not found")

    result = load_config()['database']

    # Overwrite whatever is in the override config
    for key, value in cfg.items():
        result[key] = value

    if 'database' not in result:
        result['database'] = result['dbname']

    result.pop('dbname', None)

    return result


def catalog_path_get(cfg=None) -> str:
    """Directory for uploaded frame source catalogues (paths.catalog-path).

    Defaults to ``<repo-path>/catalogs``.
    """
    if cfg is None:
        cfg = load_config()
    paths = cfg.get('paths') or {}
    if paths.get('catalog-path'):
        return str(paths['catalog-path'])
    return os.path.join(str(paths.get('repo-path') or DEFAULT_CONFIG['paths']['repo-path']), 'catalogs')
