# Stands in for "react-scripts build".
set -e
rm -rf build
mkdir -p build/static/js
echo '<!doctype html><title>Portfolio</title><div id="root"></div>' > build/index.html
echo 'console.log(1)' > build/static/js/main.9f8e.js
