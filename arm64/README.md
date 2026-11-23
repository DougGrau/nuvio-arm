# Nuvio ARM releases

Windows 11 ARM64 setup executables share the matching Linux release in this
private repository. [Windows download, build and verification instructions](windows/README.md).
The Windows package has its own recorded source commit and bundled ARM64 Java,
Skiko, player, torrent and JavaScript runtimes. Adding it preserves the Linux
installer, checksum and original release tag.

This private project contains the customized Nuvio Desktop source for Ubuntu ARM64. It includes the native Wayland HDR player, GPU Home renderer, playback controls, chapter and cursor fixes, the local11 title-bar clipping fix, the local12 playback-control sizing correction, and the local13 F-key fullscreen shortcut improvements. Release local14 added an AI upscaling setting to the Picture panel; local15 removes it again and is otherwise the local13 application. The source is merged with upstream `0.1.38-alpha` (`NuvioMedia/NuvioDesktop@35bdb2a77ca86b4141588832a3fc3ca0c80bfc4d`); releases up to local15 were based on `0.1.36-alpha` (`fca444b96ea03251fb21dc46ac5de035d3358806`).

## Build and publish an installer

Package a prepared application image with its next Debian version. The image must contain `bin/nuvio-iris`, the application JAR and native libraries, JBR runtime, and the selected Rose Gold icon.

```sh
python3 arm64/package_deb.py ready-image /path/to/Nuvio '0.1.38~alpha+local2'
```

The default output directory is `outputs/`. Use `--output-dir` to select another directory. The existing laptop command `python3 work/package/bundle.py deb-from-image APPDIR VERSION` delegates to this same builder, including the local release scripts that already call it.

Each successful build verifies the complete Debian payload, then automatically publishes the installer and its SHA-256 checksum to `DougGrau/nuvio-arm`. It uses the GitHub CLI's existing authentication. Run `gh auth login` on a new machine before publishing. No scheduled task or Actions runner is needed.

The release tag contains a snapshot of the current nonignored project source, including pending working changes. Creating that snapshot leaves the checkout, branch and staging index in place. Source snapshots record the project when the package is published. The installer itself comes from the supplied application image, so compile and verify that image before packaging.

Debian versions appear verbatim in release titles and package metadata. Git tags encode characters that Git prohibits, so `0.1.36~alpha+local10` becomes `v0.1.36%7Ealpha+local10`. Download filenames use a hyphen in place of `~` and `:` because GitHub rewrites those characters. The accompanying checksum uses the exact download filename. Debian version comparison determines the Latest release. An upload stays a draft until GitHub's asset hashes and sizes match the local files.

Use a new version when the application changes. Repeating a version with identical contents reuses its verified installer and release. A same-version content mismatch stops with a version-bump message. A failed upload retains the local `.deb` and prints this retry command.

```sh
python3 arm64/publish_release.py /path/to/nuvio-desktop-arm64_VERSION_arm64.deb
```

## Source build prerequisites

The current release combines a prepared upstream application image with locally compiled ARM native libraries and patched Compose/Skiko dependencies. A clean clone needs the corresponding JDK, native dependency headers/libraries and baseline image before reproducing that build. The included helper sources describe these inputs and the build steps. [Build support](build-support/README.md)

The small `composeApp/libs/release-client-config.jar` contains the twelve public configuration classes from the original upstream release. Its extraction script verifies the original application JAR. [Configuration provenance](build-support/release-client-config.json)

The upstream GitHub Actions workflows remain in source for reference; their
publishing jobs target upstream Android, iOS and desktop infrastructure and
are not used for these private ARM releases. The Linux uploader runs through
the local package command. The separate manual **Build, test and publish
Windows ARM64** workflow builds the Windows package, checks it on a Windows
ARM64 runner, and adds it to the matching existing Linux release. It must be
explicitly dispatched and needs GitHub Actions availability for the repository.
