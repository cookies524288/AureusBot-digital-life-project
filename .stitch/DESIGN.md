---
name: 'Aureus Console'
description: 'Solarized Light / Tango Dark retro pixel-paper console design system for AureusBot.'
title: 'Aureus Console'
version: 1.0.0
generated: true
colors:
  primary: '#866400'
  on-primary: '#fdf6e3'
  primary-hover: '#6b5000'
  secondary: '#f4eedb'
  accent: '#b58900'
  neutral: '#eee8d5'
  surface: '#fef8ea'
  on-surface: '#4a5f66'
  on-surface-variant: '#54696f'
  surface-dim: '#eee8d5'
  surface-container: '#f4eedb'
  background: '#fdf6e3'
  text-primary: '#4a5f66'
  text-secondary: '#54696f'
  text-muted: '#54696f'
  border: '#d6cfb8'
  outline: '#d6cfb8'
  border-subtle: '#e2dac2'
  error: '#b62927'
  success: '#5f6e00'
typography:
  display-lg:
    fontFamily: 'Ark Pixel'
    fontSize: 48px
    fontWeight: 700
    lineHeight: 1.2
  display-lg-mobile:
    fontFamily: 'Ark Pixel'
    fontSize: 36px
    fontWeight: 700
    lineHeight: 1.25
  headline-lg:
    fontFamily: 'Ark Pixel'
    fontSize: 32px
    fontWeight: 700
    lineHeight: 1.25
  headline-md:
    fontFamily: 'Ark Pixel'
    fontSize: 28px
    fontWeight: 600
    lineHeight: 1.25
  headline-sm:
    fontFamily: 'Ark Pixel'
    fontSize: 24px
    fontWeight: 600
    lineHeight: 1.3
  title-lg:
    fontFamily: 'Ark Pixel'
    fontSize: 20px
    fontWeight: 600
    lineHeight: 1.3
  body-md:
    fontFamily: 'Ark Pixel'
    fontSize: 16px
    fontWeight: 400
    lineHeight: 1.5
  body-sm:
    fontFamily: 'Ark Pixel'
    fontSize: 14px
    fontWeight: 400
    lineHeight: 1.5
  label-sm:
    fontFamily: 'Ark Pixel'
    fontSize: 12px
    fontWeight: 500
    lineHeight: 1.5
rounded:
  sm: 2px
  DEFAULT: 4px
  md: 6px
  lg: 8px
  xl: 12px
  full: 9999px
spacing:
  unit: 8px
  xs: 4px
  sm: 8px
  md: 16px
  lg: 24px
  xl: 32px
motion:
  fast:
    duration: 150ms
    timingFunction: ease-out
  standard:
    duration: 250ms
    timingFunction: ease-in-out
---

# Design System Specification

## Overview
Solarized Light retro pixel-paper console design system for AureusBot, pairing warm parchment surfaces (`#fdf6e3` / `#fef8ea`), aged-gold accents (`#866400`), teal-slate ink (`#4a5f66`), Ark Pixel bitmap typography, and 16×16 crisp pixel iconography.

## Colors
- **Primary (Aged Gold)**: #866400
- **On-Primary**: #fdf6e3
- **Secondary (Linen Paper)**: #f4eedb
- **Neutral Frame (Console Rail)**: #eee8d5
- **Accent (Gold Strong)**: #b58900

### Color Palette
| Role | Token | Hex | Swatch | Usage |
| :--- | :--- | :--- | :---: | :--- |
| Primary Brand | `colors.primary` | #866400 | ■ | Main action buttons, active navigation links, progress fills |
| On-Primary | `colors.on-primary` | #fdf6e3 | ■ | High-contrast text on primary background |
| Primary Hover | `colors.primary-hover` | #6b5000 | ■ | Hover states for primary interactive elements |
| Secondary | `colors.secondary` | #f4eedb | ■ | Auxiliary badges, recessed containers |
| Neutral Frame | `colors.neutral` | #eee8d5 | ■ | Left navigation rail and outer console frame |
| Accent | `colors.accent` | #b58900 | ■ | Status star, active rail indicator, highlights |
| Surface | `colors.surface` | #fef8ea | ■ | Card containers, modal backgrounds |
| Surface Dim | `colors.surface-dim` | #eee8d5 | ■ | Recessed frames, secondary panels |
| Surface Container | `colors.surface-container` | #f4eedb | ■ | Recessed containers, form input backgrounds |
| Page Background | `colors.background` | #fdf6e3 | ■ | Main viewport canvas background |
| Primary Text | `colors.text-primary` | #4a5f66 | ■ | Headings, primary readable content |
| Secondary Text | `colors.text-secondary` | #54696f | ■ | Subtitles, helper text, metadata |
| Muted Text | `colors.text-muted` | #54696f | ■ | Placeholder text, disabled labels |
| Border | `colors.border` | #d6cfb8 | ■ | Dividers, stitched rules, card borders |
| Border Subtle | `colors.border-subtle` | #e2dac2 | ■ | Subtle container borders, gauge tracks |
| Error | `colors.error` | #b62927 | ■ | Destructive actions, validation errors, unread alerts |
| Success | `colors.success` | #5f6e00 | ■ | Positive status confirmation, completed badges |

## Typography
- **Display Font**: Ark Pixel
- **Body Font**: Ark Pixel
- **Base Size**: 16px
- **Scale**: 1.25 (Major Third)

### Typography Scale
| Level | Font Family | Size | Weight | Line Height | Tailwind Class | Usage |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| Display | Ark Pixel | 48px | 700 (Bold) | 1.2 | `text-5xl font-bold` | Hero section headlines |
| Headline | Ark Pixel | 28px | 600 (Semibold) | 1.25 | `text-2xl font-semibold` | Page section titles, modal headers |
| Title | Ark Pixel | 20px | 600 (Semibold) | 1.3 | `text-xl font-semibold` | Card titles, group headers |
| Body | Ark Pixel | 16px | 400 (Regular) | 1.5 | `text-base font-normal` | Main paragraph text, list items |
| Caption | Ark Pixel | 12px | 500 (Medium) | 1.5 | `text-xs font-medium` | Timestamps, footnotes, tooltips |

## Layout & Spacing
- **Base Grid**: 8px
- **Canvas Shelf Spacing**: 80px
- **Screen Margins**: 24px
- **Overview Upper Grid**: `1.55fr / 1fr` independent vertical column stacks (`.ov-cols > .ov-col`) so expanding disclosures only shifts cards within the same column.

### Spacing & Geometry
- **Base Grid**: 8px baseline (`xs: 4px`, `sm: 8px`, `md: 16px`, `lg: 24px`, `xl: 32px`).
- **Border Radius**: 2px (`rounded-sm`), 4px (`rounded`), 6px (`rounded-md`), 8px (`rounded-lg`), 12px (`rounded-xl`), 9999px (`rounded-full`).

## Elevation & Depth
- **Flat Surface (`shadow-none`)**: Base page canvas and inline cards.
- **Raised Surface (`shadow-sm` / `shadow-md`)**: Interactive cards, dropdown menus, and sticky headers.
- **Overlay Surface (`shadow-xl`)**: Modals, drawers, and floating popovers.

## Shapes
- **Border Radius**: rounded-lg (8px)
- **Card Radius**: rounded-xl (12px)

## Motion & Micro-interaction
- **Fast (`150ms ease-out`)**: Button hover states, focus rings, and toggle switches.
- **Standard (`250ms ease-in-out`)**: Drawer transitions, modal entrances, tab switches, and global `<details>` disclosure expand/collapse (`interpolate-size: allow-keywords` + `::details-content` + `motion-panel-reveal`, disabled under `instant` and `prefers-reduced-motion`).

## Voice & Content Strategy
- **Clarity First**: Use concise, action-oriented labels for interactive controls and navigation.
- **Consistent Hierarchy**: Pair clear section headings with scannable supporting copy.

## Do's and Don'ts
- **Do**: Use semantic color and spacing tokens from `DESIGN.md` and `tailwind.config.js`, and keep icons on a crisp 16×16 integer pixel grid (`shape-rendering="crispEdges"`).
- **Don't**: Introduce ad-hoc hardcoded hex values or off-grid spacing when a design system token exists.

## Component Guidelines
- **Navigation Shell**: 56px collapsed rail expanding to 224px on hover/focus; 44px brand mark (`AureusBot`), 20px navigation icons.
- **Buttons**: Primary buttons use `bg-primary hover:bg-primary-hover text-on-primary rounded font-medium px-4 py-2`. Secondary buttons use `bg-surface-container hover:bg-surface-dim text-text-primary border border-border rounded px-4 py-2`.
- **Cards**: Surface containers use `bg-surface border border-border rounded-lg p-6`.
- **Inputs**: Form fields use `bg-surface border border-border focus:border-primary text-text-primary rounded px-3 py-2`.
