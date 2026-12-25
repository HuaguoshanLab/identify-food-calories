import { Eye, EyeOff } from 'lucide-react'
import { useState, type ComponentProps } from 'react'
import { Input } from '@/components/ui/input'
import { cn } from '@/components/ui/utils'

export function PasswordInput({ className, ...props }: Omit<ComponentProps<'input'>, 'type'>) {
  const [visible, setVisible] = useState(false)
  const Icon = visible ? EyeOff : Eye
  const field = props.name === 'confirmPassword' ? '确认密码' : '密码'
  return (
    <div className="relative">
      <Input {...props} className={cn('pr-12', className)} type={visible ? 'text' : 'password'} />
      <button
        aria-controls={props.id}
        className="absolute inset-y-0 right-0 grid w-12 cursor-pointer place-items-center rounded-lg text-muted-foreground hover:text-primary"
        disabled={props.disabled}
        onClick={() => setVisible(!visible)}
        type="button"
      >
        <span className="sr-only">{visible ? `隐藏${field}` : `显示${field}`}</span>
        <Icon aria-hidden="true" className="size-[19px]" />
      </button>
    </div>
  )
}
