import { useState } from 'react'
import { Eye, EyeOff } from 'lucide-react'
import { Input } from '../../components/common/ui'

type Props = Omit<React.ComponentProps<typeof Input>, 'type' | 'trailing'>

/** Password input with an accessible show/hide control. */
export function PasswordField(props: Props) {
  const [show, setShow] = useState(false)
  return (
    <Input
      {...props}
      type={show ? 'text' : 'password'}
      trailing={
        <button
          type="button"
          onClick={() => setShow((s) => !s)}
          aria-pressed={show}
          aria-label={show ? 'Hide password' : 'Show password'}
          className="grid h-8 w-8 place-items-center rounded text-mauve-ink hover:bg-soft hover:text-ink"
        >
          {show ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
        </button>
      }
    />
  )
}
