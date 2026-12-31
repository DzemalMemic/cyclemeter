"""Local Conan 2 recipe for the Cyclemeter C++ library and command line tools."""

from pathlib import Path

from conan import ConanFile
from conan.tools.cmake import CMake, CMakeToolchain, cmake_layout
from conan.tools.files import copy


class Cyclemeter(ConanFile):
    name = "cyclemeter"
    version = "0.1.7-dev"
    license = "MIT"
    settings = "os", "arch", "compiler", "build_type"
    package_type = "static-library"

    def export_sources(self):
        source = str(Path(self.recipe_folder).parent)
        for pattern in (
            "CMakeLists.txt",
            "LICENSE",
            "cmake/*",
            "include/*",
            "src/*",
            "tools/*.py",
            "tools/*.cpp",
        ):
            copy(
                self,
                pattern,
                src=source,
                dst=self.export_sources_folder,
                excludes="*/__pycache__/*",
            )

    def layout(self):
        cmake_layout(self)

    def generate(self):
        toolchain = CMakeToolchain(self)
        toolchain.variables["CYCLEMETER_BUILD_BENCHMARKS"] = False
        toolchain.variables["CYCLEMETER_BUILD_EXAMPLES"] = False
        toolchain.variables["CYCLEMETER_INSTALL"] = True
        toolchain.generate()

    def build(self):
        cmake = CMake(self)
        cmake.configure()
        cmake.build()

    def package(self):
        CMake(self).install()

    def package_info(self):
        self.cpp_info.libs = ["cyclemeter"]
        if self.settings.os == "Linux":
            self.cpp_info.system_libs = ["pthread"]
