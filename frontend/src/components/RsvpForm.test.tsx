import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { request } from '../test/apiExamples';
import type { RsvpRequest } from '../types';
import { MAX_GUESTS, RsvpForm } from './RsvpForm';

function setup(props: Partial<Parameters<typeof RsvpForm>[0]> = {}) {
  const onSubmit = vi.fn<(request: RsvpRequest) => Promise<boolean>>().mockResolvedValue(true);
  const user = userEvent.setup();
  render(<RsvpForm blockedReason={null} busy={false} perWheelchair={2} onSubmit={onSubmit} {...props} />);
  return { onSubmit, user };
}

const submit = () => screen.getByRole('button', { name: 'Add late RSVP' });
const nameInput = () => screen.getByRole('textbox', { name: 'Party name' });

describe('RsvpForm validation', () => {
  it("asks for the party's name and focuses it", async () => {
    const { onSubmit, user } = setup();
    await user.click(submit());
    expect(screen.getByText("Enter the party's name.")).toBeInTheDocument();
    expect(nameInput()).toHaveAttribute('aria-invalid', 'true');
    expect(nameInput()).toHaveAccessibleDescription("Enter the party's name.");
    expect(nameInput()).toHaveFocus();
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it('refuses a name longer than 80 characters', async () => {
    const { onSubmit, user } = setup();
    await user.type(nameInput(), 'x'.repeat(81));
    await user.click(submit());
    expect(screen.getByText('Use at most 80 characters.')).toBeInTheDocument();
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it.each([
    ['', 'Enter an age.'],
    ['130', 'Enter a whole number from 0 to 120.'],
    ['-1', 'Enter a whole number from 0 to 120.'],
    ['4.5', 'Enter a whole number from 0 to 120.'],
  ])('refuses the age %j', async (age, message) => {
    const { onSubmit, user } = setup();
    await user.type(nameInput(), 'Rao family');
    const ageInput = screen.getByRole('spinbutton', { name: 'Guest 1 age' });
    await user.clear(ageInput);
    if (age) await user.type(ageInput, age);
    await user.click(submit());
    expect(screen.getByText(`Guest 1: ${message}`)).toBeInTheDocument();
    expect(ageInput).toHaveAttribute('aria-invalid', 'true');
    expect(ageInput).toHaveFocus();
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it('clears an error once it is fixed', async () => {
    const { user } = setup();
    await user.click(submit());
    expect(screen.getByText("Enter the party's name.")).toBeInTheDocument();
    await user.type(nameInput(), 'R');
    expect(screen.queryByText("Enter the party's name.")).toBeNull();
    expect(nameInput()).not.toHaveAttribute('aria-invalid');
  });
});

describe('RsvpForm requests', () => {
  it('sends the documented example', async () => {
    const { onSubmit, user } = setup();
    await user.click(screen.getByRole('button', { name: 'Use an example' }));
    expect(nameInput()).toHaveValue('Sharma family');
    await user.click(submit());
    expect(onSubmit).toHaveBeenCalledWith(request('rsvp').body);
  });

  it('prepares a request the venue cannot meet, for the demo', async () => {
    const { onSubmit, user } = setup();
    await user.click(screen.getByRole('button', { name: 'Try an impossible request' }));
    expect(nameInput()).toHaveValue('Wheelchair group');
    expect(screen.getAllByRole('spinbutton')).toHaveLength(16);
    expect(screen.getByText(/16 guests, 16 using a wheelchair/)).toBeInTheDocument();
    await user.click(submit());
    expect(onSubmit).toHaveBeenCalledWith({ party: 'Wheelchair group', size: 16, ages: Array(16).fill(40), wheelchair: 16 });
  });

  it('lists the wheelchair users first, as the API expects', async () => {
    const { onSubmit, user } = setup();
    await user.type(nameInput(), '  Rao family  ');
    await user.click(screen.getByRole('button', { name: 'Add a guest' }));
    await user.click(screen.getByRole('button', { name: 'Add a guest' }));
    const ages = ['40', '81', '8'];
    for (const [i, age] of ages.entries()) {
      const input = screen.getByRole('spinbutton', { name: `Guest ${i + 1} age` });
      await user.clear(input);
      await user.type(input, age);
    }
    await user.click(screen.getByRole('checkbox', { name: 'Guest 2 uses a wheelchair' }));
    expect(screen.getByText(/3 guests, 1 elder \(70 or older\), 1 using a wheelchair/)).toBeInTheDocument();
    await user.click(submit());
    expect(onSubmit).toHaveBeenCalledWith({ party: 'Rao family', size: 3, ages: [81, 40, 8], wheelchair: 1 });
  });

  it('clears the form after the party is seated, and keeps it if not', async () => {
    const { onSubmit, user } = setup();
    await user.click(screen.getByRole('button', { name: 'Use an example' }));
    onSubmit.mockResolvedValueOnce(false);
    await user.click(submit());
    expect(nameInput()).toHaveValue('Sharma family');
    await user.click(submit());
    expect(nameInput()).toHaveValue('');
    expect(screen.getAllByRole('spinbutton')).toHaveLength(1);
  });

  it(`takes 1 to ${MAX_GUESTS} guests`, async () => {
    const { user } = setup();
    expect(screen.getByRole('button', { name: 'Remove guest 1' })).toBeDisabled();
    const add = screen.getByRole('button', { name: 'Add a guest' });
    for (let i = 1; i < MAX_GUESTS; i++) await user.click(add);
    expect(screen.getAllByRole('spinbutton')).toHaveLength(MAX_GUESTS);
    expect(add).toBeDisabled();
    await user.click(screen.getByRole('button', { name: 'Remove guest 3' }));
    expect(screen.getAllByRole('spinbutton')).toHaveLength(MAX_GUESTS - 1);
    expect(add).toBeEnabled();
  });

  it('is disabled, and says why, until there is a plan', () => {
    setup({ blockedReason: 'Generate a seating plan first, then add late guests to it.' });
    expect(screen.getByText('Generate a seating plan first, then add late guests to it.')).toBeInTheDocument();
    expect(nameInput()).toBeDisabled();
    expect(submit()).toBeDisabled();
  });

  it('cannot be sent while a run is in progress', () => {
    setup({ busy: true });
    expect(submit()).toBeDisabled();
  });
});

describe('RsvpForm duplicates', () => {
  it('refuses a party that is already seated as a late RSVP, whatever the case', async () => {
    const { onSubmit, user } = setup({ seatedParties: ['Sharma family'] });
    await user.type(nameInput(), '  sharma FAMILY ');
    await user.click(submit());
    expect(
      screen.getByText('“sharma FAMILY” is already seated as a late RSVP. If this is another family, give it a different name.'),
    ).toBeInTheDocument();
    expect(nameInput()).toHaveAttribute('aria-invalid', 'true');
    expect(onSubmit).not.toHaveBeenCalled();
    await user.clear(nameInput());
    await user.type(nameInput(), 'Sharma family (cousins)');
    await user.click(submit());
    expect(onSubmit).toHaveBeenCalledTimes(1);
  });

  it('is locked, and says why, while the last RSVP’s outcome is unknown', async () => {
    const reason = 'The last late RSVP’s outcome is unknown. Check its status above first, so the family is not added twice.';
    const { onSubmit, user } = setup({ lockedReason: reason });
    expect(screen.getByTestId('rsvp-locked')).toHaveTextContent(reason);
    expect(submit()).toBeDisabled();
    await user.click(screen.getByRole('button', { name: 'Use an example' }));
    await user.type(nameInput(), '{Enter}'); // submitting from the keyboard is refused too
    expect(onSubmit).not.toHaveBeenCalled();
  });
});
