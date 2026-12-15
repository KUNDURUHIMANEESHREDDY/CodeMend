from setuptools import setup, find_packages

with open("README.md", "r", encoding="utf-8") as f:
    long_description = f.read()

setup(
    name="codrabitt-sdk",
    version="0.1.0",
    description="Python client SDK for the CodeRabbit API Clone (codrabitt-clone)",
    long_description=long_description,
    long_description_content_type="text/markdown",
    author="CodeMend Team",
    packages=find_packages(),
    python_requires=">=3.8",
    install_requires=[
        "httpx>=0.24.0",
        "pydantic>=1.10.0",
    ],
    classifiers=[
        "Programming Language :: Python :: 3",
        "License :: OSI Approved :: MIT License",
        "Operating System :: OS Independent",
    ],
)
