# Stands in for "astro build".
set -e
rm -rf dist
mkdir -p dist/_astro
echo '<!doctype html><title>Bakery</title><h1>Bakery</h1>' > dist/index.html
echo '<!doctype html><title>Not found</title><h1>Not found</h1>' > dist/404.html
echo 'h1{color:brown}' > dist/_astro/index.4f1c.css
