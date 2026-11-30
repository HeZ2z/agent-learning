/** Maps POST /identity 409 sub-codes to inline hint messages */
export const IDENTITY_409_HINTS: Record<string, string> = {
  PIN_REQUIRED: '该用户已设置 PIN，请输入 PIN 恢复',
  PIN_MISMATCH: 'PIN 不匹配，请重试',
  PIN_NOT_EXPECTED: '该用户未设置 PIN，无需 PIN 即可恢复。如需设置 PIN，请进入后前往个人资料页',
};

/** Maps PIN management 409 sub-codes to inline hint messages */
export const PIN_409_HINTS: Record<string, string> = {
  PIN_ALREADY_SET: '已设置 PIN，如需更改请使用修改功能',
  PIN_NOT_SET: '当前未设置 PIN，请先设置 PIN',
  PIN_MISMATCH: '当前 PIN 不匹配，请重试',
};
