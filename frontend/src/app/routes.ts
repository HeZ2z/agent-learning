export type Route =
  | { name: 'start' }
  | { name: 'path' }
  | { name: 'pathNode'; nodeId: string }
  | { name: 'pathNodePractice'; nodeId: string }
  | { name: 'user' }
  | { name: 'materialStudy' };

export function parseHashRoute(hash: string): Route {
  const withoutHash = hash.startsWith('#') ? hash.slice(1) : hash;

  // #/ or # or empty -> start
  if (withoutHash === '' || withoutHash === '/') {
    return { name: 'start' };
  }

  // Must start with /
  if (!withoutHash.startsWith('/')) {
    return { name: 'start' };
  }

  const parts = withoutHash.slice(1).split('/');

  // #/path -> path
  if (parts.length === 1 && parts[0] === 'path') {
    return { name: 'path' };
  }

  // Priority: practice sub-route before node route
  // #/path/{nodeId}/practice -> pathNodePractice
  if (parts.length === 3 && parts[0] === 'path' && parts[2] === 'practice') {
    return { name: 'pathNodePractice', nodeId: decodeURIComponent(parts[1]) };
  }

  // #/path/{nodeId} -> pathNode
  if (parts.length === 2 && parts[0] === 'path') {
    return { name: 'pathNode', nodeId: decodeURIComponent(parts[1]) };
  }

  // #/user -> user
  if (parts.length === 1 && parts[0] === 'user') {
    return { name: 'user' };
  }

  // #/material-study -> materialStudy
  if (parts.length === 1 && parts[0] === 'material-study') {
    return { name: 'materialStudy' };
  }

  // Unknown -> fallback to start
  return { name: 'start' };
}
