#!/bin/sh
# Finder starts .command files in Terminal. Locate the extracted bundle even
# when launched from a different working directory.
case "$0" in
    /*) script=$0 ;;
    *)  script=./$0 ;;
esac
setup_dir=${script%/*}
if [ ! -f "$setup_dir/install_browser.py" ] || [ ! -f "$setup_dir/posix_launcher.py" ] || [ ! -f "$setup_dir/browser_env.py" ]; then
    echo "Extract the full eLabLink setup archive, then run this installer again." >&2
    exit 1
fi

# Homebrew, python.org and Conda may be absent from Finder's default PATH.
for python in "${CONDA_PREFIX:+$CONDA_PREFIX/bin/python3}" python3 \
        /opt/homebrew/bin/python3 /usr/local/bin/python3 \
        /Library/Frameworks/Python.framework/Versions/Current/bin/python3 \
        python3.14 python3.13 python3.12 python3.11 python3.10; do
    if [ -n "$python" ] && "$python" -I -c 'import sys; sys.exit(sys.version_info < (3, 10))' >/dev/null 2>&1; then
        exec "$python" -I "$setup_dir/install_browser.py" "$@"
    fi
done
echo "Install Python 3.10 or newer (or activate a Conda environment with it), then run setup again." >&2
exit 1
