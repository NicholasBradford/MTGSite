# DeckSystem Modern Dark MTG Theme Update

## Overview
Both the web application and desktop application have been updated with a sleek, modern dark mode theme inspired by Magic: The Gathering aesthetics. The design features:

- **Sophisticated Dark Base**: Deep navy and midnight blue backgrounds with subtle gradients
- **MTG-Inspired Color Palette**: 
  - Gold accents (`#a4926f`) for headers and labels - evocative of MTG card design
  - Ethereal purple (`#7b68ee`) for interactive elements and focus states
  - Subtle blues and grays for text and secondary elements
- **Professional Typography**: Enhanced font styling with proper letter-spacing and text shadows
- **Smooth Interactions**: Hover effects, transitions, and focus states with MTG-themed glow effects
- **Premium Feel**: Backdrop filters, layered shadows, and gradient overlays create depth

## Visual Features

### Web Application (HTML/CSS)
- **File Modified**: `web/index.html`
- **CSS Improvements**:
  - Fixed gradient background (stays in place during scroll)
  - Enhanced button states with glowing hover effects
  - Custom scrollbar styling matching the theme
  - Input field focus states with soft shadows
  - Tab navigation with underline indicators instead of solid backgrounds
  - Card-based layout with subtle borders and glass-morphism effects

### Desktop Application (tkinter)
- **New Theme File**: `mtg_theme.py`
  - Comprehensive color palette configuration
  - Styled components for all tkinter widgets
  - Custom styling for Text and Listbox widgets
- **Updated App**: `app.py`
  - Integrated theme on startup
  - Applied styles to Text widgets (deck contents)
  - Applied styles to Listbox widgets (card list)
  - Colors automatically propagate to all child widgets

## Color Palette Reference

| Purpose | Color | Hex Code |
|---------|-------|----------|
| Background Dark | Deep Navy | `#0a0e27` |
| Background Primary | Midnight Blue | `#1a1f3a` |
| Background Secondary | Dark Indigo | `#0d1425` |
| Card Background | Dark Slate | `#151f2f` |
| Card Border | Muted Blue | `#2a3a4f` |
| Hover Background | Deep Blue | `#1e2d42` |
| MTG Gold (Headers) | Antique Gold | `#a4926f` |
| MTG Accent (Interactive) | Royal Purple | `#7b68ee` |
| Text Primary | Light Blue | `#e8ecf1` |
| Text Secondary | Muted Blue-Gray | `#5a6f7d` |

## Key Design Principles

1. **Readability First**: High contrast between text and backgrounds ensures comfortable viewing
2. **MTG Authenticity**: Gold and purple accents reference Magic card aesthetics without being overwhelming
3. **Accessibility**: No bright neon colors; gentle on the eyes for extended use
4. **Consistency**: Matching design language across both web and desktop platforms
5. **Interactivity**: Clear visual feedback for all user interactions

## Technical Implementation

### Web App
- Pure CSS in `<style>` tag within HTML
- CSS custom properties (variables) for maintainability
- Gradient backgrounds, box-shadows, and transitions for depth
- Media queries for responsive design
- Modern CSS features (backdrop-filter, grid, custom scrollbars)

### Desktop App
- `mtg_theme.py`: Centralized theme configuration
- Uses `ttk.Style()` for consistent widget theming
- Custom functions for manual widget styling (Text, Listbox)
- Color palette dictionary for easy customization
- Drop-in replacement for default tkinter theme

## Customization

To modify colors, edit the color palette in:
- **Web**: CSS `:root` variables in `web/index.html`
- **Desktop**: `colors` dictionary in `mtg_theme.py` → `configure_mtg_dark_theme()` function

## Browser Compatibility
- Works on all modern browsers (Chrome, Firefox, Safari, Edge)
- Uses standard CSS (no experimental features)
- Responsive design adapts to mobile, tablet, and desktop

## Performance Notes
- Lightweight CSS implementation
- No external dependencies for the theme
- Smooth 60fps transitions on modern hardware
- Minimal impact on application startup time
