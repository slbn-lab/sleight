# sleight

Copyright © 2026 sleight contributors

The sleight source code, including its reconstructed audio processing, and its fitted head and room models are available under the [GNU General Public License, version 3 only](LICENSE) (GPL-3.0-only). You can redistribute and modify them under those terms. They come without warranty, including any implied warranty of merchantability or fitness for a particular purpose.

The fitted models in `src/sleight/hrtf/fit-*.npy` and `src/sleight/hrtf/room-*.npy` come from the [reference measurements](docs/recovery.md). The reference plug-ins and their original data are separate and are not distributed with sleight.

## Materials with separate terms

- The four SADIE II measurement grids carry the University of York's [Apache 2.0 license](src/sleight/hrtf/LICENSE.txt). See the [measurement and conversion record](src/sleight/hrtf/NOTICE.txt).
- The font files retain their own licenses for [Andada Pro](src/sleight/qml/fonts/AndadaPro-OFL.txt), [Radio Canada](src/sleight/qml/fonts/RadioCanada-OFL.txt), [Sometype Mono](src/sleight/qml/fonts/SometypeMono-OFL.txt) and [Pretendard](src/sleight/qml/deck/PRETENDARD-LICENSE.txt).
- Dependencies retain their own terms. A packaged release must account for the versions it ships, including Pedalboard and Qt. Keep their license and attribution files with the build.
