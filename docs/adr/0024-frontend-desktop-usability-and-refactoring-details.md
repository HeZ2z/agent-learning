# 0024: Frontend Desktop Usability and Refactoring Details

## Status
Accepted

## Context
Following the overall migration to Tailwind CSS v4 and Radix UI Primitives (ADR-0023), we need to resolve specific layout and usability design decisions for the core desktop pages in the 408 Data Structure preparation loop. The application is strictly desktop-only, allowing us to build high-density, viewport-optimized layouts.

## Decisions

### 1. Profiling Wizard (`ProfilingWizard.tsx`)
- **Mastery Selection**: Replace separate checkboxes with a segmented mastery card selector per module (choices: Comfortable, Weak, Not Started).
- **Mutual Exclusion**: Comfortable and Weak statuses are mutually exclusive.
- **Unavailable Modules**: Modules marked with `available: false` (not yet developed/activated) will have their "Comfortable" option disabled/hidden, leaving only "Weak" or "Not Started".

### 2. Path Page (`PathPage.tsx`)
- **Grid Layout**: Adopt a 3-column winding/zig-zag (蛇形交错) grid layout for the path nodes.
- **Node Cards**: Card heights are unified to prevent vertical layout shifting. Node status determines the style (Academic Blue for active, Geek Teal for completed, Slate-400 for locked).
- **Node Connections**: Render connections using localized, relative SVG curves without JavaScript dynamic coordinate calculations.
- **Rationale Disclosure**: Node generation rationale is moved out of the card body into a hover tooltip or side details overlay, preserving space for node content.

### 3. Practice Page (`PathNodePracticePage.tsx`)
- **Split Layout**: Refactor the page into a LeetCode-style split-screen layout (45% left question pane, 55% right editor pane).
- **Question Pane (Left)**: Renders node title, description, constraints, example cards, and multiple-choice questions in an independently scrollable pane.
- **Editor Pane (Right)**: Renders the coding textarea styled as a dark-mode code editor with monospace typography, followed by a sticky bottom action bar (Run/Submit) and run/compile feedback output.

### 4. Learning Workspace (`LearningWorkspace.tsx`)
- **Viewport Lock**: Lock the workspace wrapper height to the screen viewport (`h-[calc(100vh-190px)]`) to eliminate overall page scroll.
- **Three-Column Independent Scroll**:
  - Left Column (Knowledge Panel) scrolls independently.
  - Right Column (Resource Panel) scrolls independently.
  - Center Column (Conversation Panel / AI Chat) scrolls the message list independently, while the bottom input box (composer) and action buttons remain sticky at the bottom of the viewport.

### 5. Material Study Page (`MaterialStudyPage.tsx`)
- **Layout Alignment**: The page layout is aligned with the Learning Workspace's three-column layout pattern.
- **Three-Column Independent Scroll**:
  - Left Column (Material Library Panel) scrolls independently, presenting study materials.
  - Center Column (Material Question Panel / AI Assistant) scrolls the message list independently with a sticky composer at the bottom.
  - Right Column scrolls its contents (Material Content Panel, Resource Studio Panel, Material Summary Panel, and Backflow Signal Panel) independently, maximizing high-density vertical workspace utilization.

## Consequences
- Better space utilization on desktop screens.
- Zero layout shifting in the path map.
- Better UX for reading questions and writing code side-by-side.
- Sticky AI chat composer and assistant composer prevents long scroll exhaustion.
- Unified aesthetic and interaction model across both Learning and Material Study workspaces.
- Reduced dependencies by utilizing CSS/SVG and lightweight React state instead of heavy external UI libraries.
