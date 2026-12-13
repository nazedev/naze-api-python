from setuptools import setup, find_packages

setup(
    name="naze-api",
    version="2.1.1",
    packages=find_packages(),
    include_package_data=True,
    package_data={"naze": ["py.typed"]},
    install_requires=[
        "httpx>=0.24.0",
    ],
)
