"""Setup script for fantasy-hockey-cli."""

from setuptools import find_packages, setup

setup(
    name="fantasy-hockey-cli",
    version="0.1.0",
    description="Fantasy Hockey Strategy CLI",
    author="Your Name",
    author_email="your.email@example.com",
    packages=find_packages(where="src"),
    package_dir={"": "src"},
    python_requires=">=3.10",
    install_requires=[
        "typer>=0.9.0",
        "rich>=13.7.0",
        "requests>=2.31.0",
        "requests-oauthlib>=1.3.1",
        "pandas>=2.1.0",
        "numpy>=1.26.0",
        "scipy>=1.11.0",
        "sqlalchemy>=2.0.0",
        "alembic>=1.12.0",
        "pydantic>=2.5.0",
        "pydantic-settings>=2.1.0",
        "python-dotenv>=1.0.0",
        "keyring>=24.3.0",
        "diskcache>=5.6.3",
    ],
    entry_points={
        "console_scripts": [
            "fantasy-hockey=fantasy_hockey.cli.app:app",
        ],
    },
)
