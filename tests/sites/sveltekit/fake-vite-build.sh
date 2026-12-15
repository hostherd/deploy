# Stands in for "vite build" with @sveltejs/adapter-static.
set -e
rm -rf build
mkdir -p build/_app/immutable
echo '<!doctype html><title>Events</title><h1>Events</h1>' > build/index.html
echo 'console.log(1)' > build/_app/immutable/start.c0ffee.js
