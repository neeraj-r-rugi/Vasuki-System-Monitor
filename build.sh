#!/bin/bash
pyinstaller --onefile \
    --clean \
    --noconfirm \
    --collect-submodules textual \
    --name vasuki \
    main.py
