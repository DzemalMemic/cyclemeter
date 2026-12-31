"""Generate local-only vcpkg and Homebrew recipes pinned to the checkout's sources."""

import hashlib
import json
from pathlib import Path
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.1.7-dev"


def prepare(destination):
    destination.mkdir(parents=True, exist_ok=False)
    archive = destination / "cyclemeter.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        for pattern in (
            "LICENSE",
            "CMakeLists.txt",
            "include/**/*.h",
            "src/**/*.h",
            "src/**/*.cpp",
            "tools/*.py",
            "tools/*.cpp",
            "cmake/*.in",
            "cmake/*.cmake",
        ):
            for item in sorted(ROOT.glob(pattern)):
                tar.add(item, "cyclemeter/" + item.relative_to(ROOT).as_posix())
    sha = hashlib.sha256(archive.read_bytes()).hexdigest()
    formula = destination / "Formula"
    formula.mkdir()
    (formula / "cyclemeter.rb").write_text(f'''class Cyclemeter < Formula
  desc "Measure C++ code blocks with hardware performance counters"
  homepage "https://github.com/DzemalMemic/cyclemeter"
  url "{archive.as_uri()}"
  version "{VERSION}"
  sha256 "{sha}"
  license "MIT"
  depends_on "cmake" => :build
  depends_on "python"

  def install
    system "cmake", "-S", ".", "-B", "build",
           "-DCYCLEMETER_BUILD_EXAMPLES=OFF", "-DCYCLEMETER_BUILD_BENCHMARKS=OFF",
           *std_cmake_args
    system "cmake", "--build", "build"
    system "cmake", "--install", "build"
  end

  test do
    assert_match "compare", shell_output("#{{bin}}/cyclemeter --help")
  end
end
''')
    port = destination / "ports" / "cyclemeter"
    port.mkdir(parents=True)
    manifest = {
        "name": "cyclemeter",
        "version-string": VERSION,
        "license": "MIT",
        "dependencies": [
            {"name": p, "host": True} for p in ("vcpkg-cmake", "vcpkg-cmake-config")
        ],
    }
    (port / "vcpkg.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (port / "portfile.cmake").write_text(f'''vcpkg_check_linkage(ONLY_STATIC_LIBRARY)
set(archive "${{CURRENT_PORT_DIR}}/../../cyclemeter.tar.gz")
file(SHA256 "${{archive}}" digest)
if(NOT digest STREQUAL "{sha}")
    message(FATAL_ERROR "Cyclemeter snapshot checksum changed")
endif()
vcpkg_extract_source_archive(SOURCE_PATH ARCHIVE "${{archive}}")
vcpkg_cmake_configure(SOURCE_PATH "${{SOURCE_PATH}}" OPTIONS
    -DCYCLEMETER_BUILD_EXAMPLES=OFF -DCYCLEMETER_BUILD_BENCHMARKS=OFF)
vcpkg_cmake_install()
vcpkg_cmake_config_fixup(CONFIG_PATH lib/cmake/cyclemeter)
file(MAKE_DIRECTORY "${{CURRENT_PACKAGES_DIR}}/tools")
file(RENAME "${{CURRENT_PACKAGES_DIR}}/bin" "${{CURRENT_PACKAGES_DIR}}/tools/cyclemeter")
file(REMOVE_RECURSE "${{CURRENT_PACKAGES_DIR}}/debug/include" "${{CURRENT_PACKAGES_DIR}}/debug/bin"
    "${{CURRENT_PACKAGES_DIR}}/debug/share" "${{CURRENT_PACKAGES_DIR}}/share/licenses")
vcpkg_install_copyright(FILE_LIST "${{SOURCE_PATH}}/LICENSE")
''')
    print(sha, archive)


if __name__ == "__main__":
    prepare(Path(sys.argv[1]).resolve())
