# Stands in for "next build" with output: 'export'.
set -e
rm -rf out
mkdir -p out/_next/static/chunks
echo '<!doctype html><title>Restaurant</title><h1>Restaurant</h1>' > out/index.html
echo '<!doctype html><title>Not found</title>' > out/404.html
echo 'console.log(1)' > out/_next/static/chunks/main-a1b2.js
