#!/bin/bash
pyinstaller --onefile \
    --clean \
    --noconfirm \
    --collect-submodules textual \
    --name vasuki \
    main.py

mv dist/vasuki vasuki
rm -rf build vasuki.spec dist
