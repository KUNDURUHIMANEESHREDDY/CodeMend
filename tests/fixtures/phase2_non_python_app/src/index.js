"use strict";

function add(first, second) {
  return first + second;
}

function main() {
  const total = add(1, 2);
  console.log(`total=${total}`);
}

main();

module.exports = { add };
