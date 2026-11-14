const { createRequire } = require('module');
const less = createRequire(require('path').join(require('child_process').execSync('npm root -g').toString().trim(), 'powerbi-visuals-tools', 'package.json'))('less');

module.exports = function (source) {
    const callback = this.async();
    less.render(source, { filename: this.resourcePath }).then(result => {
        callback(null, `const style = document.createElement('style'); style.textContent = ${JSON.stringify(result.css)}; document.head.appendChild(style);`);
    }).catch(callback);
};
