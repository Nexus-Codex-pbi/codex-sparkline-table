const fs = require('fs');

module.exports = function () {
    const modules = JSON.parse(fs.readFileSync(this.getOptions().mapPath, 'utf8'));
    const compiled = modules[this.resourcePath];
    if (!compiled) throw new Error(`No emitted source for ${this.resourcePath}`);
    return fs.readFileSync(compiled, 'utf8');
};
