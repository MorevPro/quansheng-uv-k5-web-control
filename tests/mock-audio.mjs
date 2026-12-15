import { createRequire, syncBuiltinESMExports } from 'node:module';
const require = createRequire(import.meta.url);
const childProcess = require('node:child_process');
const spawn = childProcess.spawn;
childProcess.spawn = (executable, args, options) => executable === '/usr/bin/ffmpeg'
  ? spawn('/bin/sleep', ['120'], options) : spawn(executable, args, options);
syncBuiltinESMExports();
