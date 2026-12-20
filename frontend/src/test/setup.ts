import '@testing-library/jest-dom/vitest';
import { cleanup } from '@testing-library/react';
import { afterEach, beforeEach, vi } from 'vitest';

// jsdom lays nothing out: scrolling and printing do nothing there, so record the calls.
beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
  window.print = vi.fn();
});

afterEach(() => {
  cleanup();
  window.localStorage.clear();
});
