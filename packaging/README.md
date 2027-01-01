# Local development packages

Run these commands from the repository root. These recipes use the working copy, including
changes to uncommitted source files. The package version `0.1.8-dev` identifies local builds.
None of these commands publishes to a registry. Use C++17 and CMake 3.16 or newer.

## Conan 2

With a detected compiler profile, run `conan create packaging --no-remote`.
Use `cyclemeter/0.1.8-dev` with CMakeDeps. Make sure your Conan settings include the installed
compiler version. The recipe builds the static library, headers and command line tools.

## vcpkg overlay and Homebrew formula

Create a new output directory with `python3 packaging/local.py /absolute/path/to/snapshot`.
Keep the directory together. Each recipe verifies the archive against the generated SHA-256.
Generate a fresh snapshot after changing the sources. The Homebrew URL points to the absolute local path.

For a classic vcpkg installation run
`vcpkg install cyclemeter --overlay-ports=/absolute/path/to/snapshot/ports`.
The CLI is installed below `tools/cyclemeter` in the triplet directory.
Set CMake's toolchain file to vcpkg's `scripts/buildsystems/vcpkg.cmake`.

For Homebrew copy `Formula/cyclemeter.rb` into a local tap you maintain, inspect the formula
and use `brew install --build-from-source owner/tap/cyclemeter` with that tap's name.
The formula depends on CMake and Python. A local file URL is only usable on that machine.

For CMake consumers use `find_package(cyclemeter CONFIG REQUIRED)` and link
`cyclemeter::cyclemeter`. Rebuild consumers with the matching headers and library, since
`DistributionSummary` has grown.
