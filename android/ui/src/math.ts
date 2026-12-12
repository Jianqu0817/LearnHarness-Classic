import type {Root, RootContent} from 'hast'

// Tutors frequently put ordinary percentages into formulas. KaTeX treats
// an unescaped % as the start of a comment and would hide the rest of the line.
export function literalPercentages() {
  return (root: Root) => {
    function walk(node: Root | RootContent) {
      if (node.type === 'element' && node.tagName === 'code') {
        const classes = node.properties.className
        if (Array.isArray(classes) && (classes.includes('math-inline') || classes.includes('math-display'))) {
          for (const child of node.children) {
            if (child.type === 'text') child.value = child.value.replace(/(?<!\\)%/g, '\\%')
          }
        }
      } else if ('children' in node) node.children.forEach(walk)
    }
    walk(root)
  }
}
