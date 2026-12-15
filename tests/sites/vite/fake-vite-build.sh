# Stands in for "vite build": the page gets the build's VITE_API_URL, as Vite would put it in.
set -e
rm -rf dist
mkdir -p dist/assets
sed "s|%VITE_API_URL%|$VITE_API_URL|" index.html > dist/index.html
cp src/main.js dist/assets/main-3f2a1b.js
