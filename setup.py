"""Filter test_*.py modules out of the built specplane wheel."""

from setuptools import setup
from setuptools.command.build_py import build_py as _build_py


class build_py(_build_py):
    def find_package_modules(self, package, package_dir):
        return [
            (pkg, mod, path)
            for pkg, mod, path in super().find_package_modules(package, package_dir)
            if not (pkg == "specplane" and mod.startswith("test_"))
        ]


setup(cmdclass={"build_py": build_py})
