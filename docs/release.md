# Preparing a sleight archive

The [installation commands](../README.md#on-a-mac) need a link to a source archive and its SHA-256 checksum.

Use a clean checkout. Include the [GNU GPLv3 text](../LICENSE), [credits](../NOTICE.md) and bundled third-party notices in the archive. Keep vendor software, private recordings and study files out of releases.

1. **Choose the commit.** Verify the support contact in `src/sleight/__init__.py`. Keep the two README placeholders in the source so the hosted tests can substitute their own archive.
2. **Make the archive.** Run this in a clean checkout of that commit.

   ```sh
   git archive --format=tar.gz --prefix=sleight/ -o sleight-$(git rev-parse --short HEAD).tar.gz HEAD
   ```

   The `sleight/` prefix matters: both lines unpack with `--strip-components 1`. The same `.tar.gz` serves Mac and Windows; Windows' `tar` reads it.
3. **Take its checksum.**

   ```sh
   shasum -a 256 sleight-*.tar.gz      # macOS
   sha256sum sleight-*.tar.gz          # Linux
   ```

   The first 64 characters are the value for `ARCHIVE_SHA256`. Windows compares it without regard to case.
4. **Publish the archive** where an https link reaches it, such as a release on the public repository. A changed archive needs a new checksum.
5. **Send the link and the checksum by different routes** when you can, for example the link in a message and the checksum on the public repository's README. The check then catches a substituted archive as well as a damaged one. Sent together, it catches damage in transit only.
6. **Fill a copy of both lines** by replacing `ARCHIVE_URL` and `ARCHIVE_SHA256`, and try the filled line once yourself on Linux in a scratch `HOME` if no Mac or PC is at hand: a wrong checksum must print `sleight-install-checksum` and leave nothing behind.

## Moving to another uv

The installers bring uv when it is missing. Its version and the SHA-256 of each platform archive are in `tools/uv-release.txt`, with the page they came from. To update uv, change the version, copy each hash from that release's `<file>.sha256`, and run `uv run python -m unittest discover -s tests`. `tests/test_mac_install.py` checks the file's form, and the hosted workflow (`.github/workflows/installers.yml`) runs both installers on real Windows and macOS runners.
