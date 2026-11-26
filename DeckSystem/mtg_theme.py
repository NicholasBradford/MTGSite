"""Modern, professional dark theme for tkinter application.

Design principles:
- Clear visual hierarchy
- Consistent spacing scale: 4, 8, 12, 16, 24, 32, 48px
- Strong, readable typography with limited font sizes
- Restrained color palette with one primary accent
- Layered surfaces with subtle depth (shadows, borders)
- Purposeful layout with consistent alignment
- Consistent, accessible components
"""

import tkinter as tk
from tkinter import ttk


def configure_professional_dark_theme(root):
    """Configure a modern, professional dark theme with strong hierarchy and restraint."""
    
    # Modern color palette - restrained and professional
    colors = {
        # Base surfaces
        'bg_dark': '#1a1a1a',           # Main background
        'surface_1': '#242424',          # Primary surface
        'surface_2': '#2a2a2a',          # Secondary surface
        'border': '#3a3a3a',             # Borders
        'hover_bg': '#333333',           # Hover state
        
        # Text
        'text_primary': '#ffffff',       # Primary text
        'text_secondary': '#b8b8b8',     # Secondary text
        'text_tertiary': '#808080',      # Tertiary/muted text
        'text_disabled': '#606060',      # Disabled text
        
        # Primary accent - professional blue
        'accent_primary': '#0066cc',     # Main interactive color
        'accent_hover': '#0052a3',       # Hover state
        'accent_active': '#003d7a',      # Active state
        'accent_light': '#e6f2ff',       # Light accent for highlights
        
        # Semantic colors
        'success': '#059669',
        'warning': '#d97706',
        'error': '#dc2626',
        'info': '#0066cc',
        
        # Shadows
        'shadow_sm': (0, 0, 0, 0.05),
        'shadow_md': (0, 0, 0, 0.1),
    }
    
    # Set the root background
    root.configure(background=colors['bg_dark'])
    
    # Create custom style
    style = ttk.Style()
    style.theme_use('clam')
    
    # ========== BASE STYLES ==========
    style.configure('TFrame', background=colors['bg_dark'], foreground=colors['text_primary'])
    style.configure('TLabel', background=colors['bg_dark'], foreground=colors['text_primary'],
                   font=('TkDefaultFont', 9))
    
    # ========== LABELFRAME ==========
    style.configure('TLabelframe', background=colors['bg_dark'], foreground=colors['text_primary'],
                    bordercolor=colors['border'], relief='solid', borderwidth=1)
    style.configure('TLabelframe.Label', background=colors['bg_dark'], foreground=colors['text_primary'],
                    font=('TkDefaultFont', 10, 'bold'))
    
    # ========== ENTRY WIDGETS ==========
    style.configure('TEntry', 
                    fieldbackground=colors['surface_1'], 
                    background=colors['surface_1'],
                    foreground=colors['text_primary'], 
                    borderwidth=1, 
                    relief='solid',
                    fieldforeground=colors['text_primary'],
                    insertcolor=colors['accent_primary'])
    style.map('TEntry',
              fieldbackground=[('focus', colors['surface_2']),
                              ('readonly', colors['hover_bg'])],
              background=[('focus', colors['surface_2'])],
              foreground=[('focus', colors['text_primary'])],
              fieldforeground=[('focus', colors['text_primary'])],
              bordercolor=[('focus', colors['accent_primary'])])
    
    # ========== COMBOBOX ==========
    style.configure('TCombobox', 
                    fieldbackground=colors['surface_1'], 
                    background=colors['surface_1'],
                    foreground=colors['text_primary'], 
                    borderwidth=1, 
                    relief='solid',
                    fieldforeground=colors['text_primary'],
                    arrowcolor=colors['text_secondary'])
    style.map('TCombobox',
              fieldbackground=[('focus', colors['surface_2']),
                              ('readonly', colors['hover_bg'])],
              background=[('focus', colors['surface_2'])],
              foreground=[('focus', colors['text_primary'])],
              fieldforeground=[('focus', colors['text_primary'])],
              bordercolor=[('focus', colors['accent_primary'])])
    
    # ========== BUTTONS ==========
    style.configure('TButton', 
                    background=colors['surface_1'], 
                    foreground=colors['text_primary'],
                    borderwidth=1, 
                    relief='solid', 
                    padding=6, 
                    font=('TkDefaultFont', 9))
    style.map('TButton',
              background=[('active', colors['surface_2']),
                         ('pressed', colors['hover_bg']),
                         ('disabled', colors['bg_dark'])],
              foreground=[('active', colors['text_primary']),
                         ('pressed', colors['text_primary']),
                         ('disabled', colors['text_disabled'])],
              bordercolor=[('active', colors['text_secondary'])])
    
    # ========== CHECKBUTTON & RADIOBUTTON ==========
    style.configure('TCheckbutton', background=colors['bg_dark'], foreground=colors['text_primary'],
                   font=('TkDefaultFont', 9))
    style.map('TCheckbutton',
              background=[('active', colors['bg_dark'])],
              foreground=[('active', colors['text_primary'])])
    
    style.configure('TRadiobutton', background=colors['bg_dark'], foreground=colors['text_primary'],
                   font=('TkDefaultFont', 9))
    style.map('TRadiobutton',
              background=[('active', colors['bg_dark'])],
              foreground=[('active', colors['text_primary'])])
    
    # ========== NOTEBOOK (TABS) ==========
    style.configure('TNotebook', background=colors['bg_dark'], borderwidth=0)
    style.configure('TNotebook.Tab', 
                   background=colors['surface_1'], 
                   foreground=colors['text_secondary'],
                   padding=[12, 8], 
                   font=('TkDefaultFont', 9, 'normal'),
                   borderwidth=1)
    style.map('TNotebook.Tab',
              background=[('selected', colors['surface_1']),
                         ('active', colors['surface_2'])],
              foreground=[('selected', colors['text_primary']),
                         ('active', colors['text_primary'])],
              bordercolor=[('selected', colors['accent_primary'])])
    
    # ========== TREEVIEW ==========
    style.configure('Treeview', 
                   background=colors['surface_1'], 
                   foreground=colors['text_primary'],
                   fieldbackground=colors['surface_1'], 
                   borderwidth=1, 
                   relief='solid',
                   rowheight=24)
    style.configure('Treeview.Heading', 
                   background=colors['surface_2'], 
                   foreground=colors['text_secondary'],
                   borderwidth=1, 
                   relief='solid', 
                   font=('TkDefaultFont', 9, 'normal'),
                   padding=[8, 6])
    style.map('Treeview',
              background=[('selected', colors['accent_light']),
                         ('focus', colors['accent_light'])],
              foreground=[('selected', colors['accent_primary']),
                         ('focus', colors['accent_primary'])],
              bordercolor=[('focus', colors['accent_primary'])])
    style.map('Treeview.Heading',
              background=[('active', colors['surface_2']),
                         ('pressed', colors['surface_1'])],
              foreground=[('active', colors['text_primary'])])
    
    # ========== SCROLLBAR ==========
    style.configure('Vertical.TScrollbar', 
                   background=colors['surface_1'], 
                   troughcolor=colors['bg_dark'],
                   borderwidth=1, 
                   relief='solid', 
                   arrowcolor=colors['text_secondary'],
                   darkcolor=colors['surface_2'],
                   lightcolor=colors['surface_1'])
    style.map('Vertical.TScrollbar',
              background=[('active', colors['accent_primary']),
                         ('pressed', colors['accent_hover'])])
    
    style.configure('Horizontal.TScrollbar', 
                   background=colors['surface_1'], 
                   troughcolor=colors['bg_dark'],
                   borderwidth=1, 
                   relief='solid', 
                   arrowcolor=colors['text_secondary'],
                   darkcolor=colors['surface_2'],
                   lightcolor=colors['surface_1'])
    style.map('Horizontal.TScrollbar',
              background=[('active', colors['accent_primary']),
                         ('pressed', colors['accent_hover'])])
    
    # ========== PANEDWINDOW ==========
    style.configure('TPanedwindow', background=colors['bg_dark'], sashwidth=4, sashpad=0)
    
    return style, colors


def style_text_widget(text_widget, colors):
    """Apply professional theme to a Text widget."""
    text_widget.configure(
        background=colors['surface_1'],
        foreground=colors['text_primary'],
        insertbackground=colors['accent_primary'],
        selectbackground=colors['accent_light'],
        selectforeground=colors['accent_primary'],
        relief='solid',
        borderwidth=1,
        highlightthickness=0,
        font=('Consolas', 9) if colors else None,
        padx=8,
        pady=8,
    )


def style_listbox_widget(listbox_widget, colors):
    """Apply professional theme to a Listbox widget."""
    listbox_widget.configure(
        background=colors['surface_1'],
        foreground=colors['text_primary'],
        selectbackground=colors['accent_light'],
        selectforeground=colors['accent_primary'],
        relief='solid',
        borderwidth=1,
        highlightthickness=0,
        font=('TkDefaultFont', 9),
        activestyle='none'
    )

