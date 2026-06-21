# Full 11-node path sample for 1.0

1.0 represents complete coverage of the five main path modules by generating all 11 path-node templates: linear list 2, stack/queue 2, tree/binary tree 3, searching 2, and sorting 2. Student profile and diagnosis evidence may affect ordering, recommended target, initial node state, and rationale, but not whether a node exists.

This replaces the earlier 7-node sample because one node per shallow module only proved that a module was touched, not that it was meaningfully covered. The new lower bound is 2 nodes per shallow module plus 3 nodes for the deep tree/binary-tree vertical slice, giving 11 nodes without expanding 1.0 into a full textbook matrix.

Path planning should generate the full 11-node set instead of a personalized subset. Subset pruning would require a separate node-existence decision layer, make diagnosis coverage harder to test, and leave some students without visible coverage of all five modules. Full generation keeps the path map stable while still allowing personalization through ordering, recommended target, state initialization, and rationale.

Searching replaces strings in the 1.0 main path because the frozen node set and 408 high-frequency coverage now prioritize sequential/binary search and BST over string matching. Hash tables and strings remain outside the 1.0 main path and can be revisited in later iterations.
