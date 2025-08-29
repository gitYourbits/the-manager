import { Bot, User } from "lucide-react";
import { useEffect, useRef } from "react";
import { ScrollArea } from "@/components/ui/scroll-area";
import { ChatInput } from "./ChatInput";
import { Chat } from "../layout/AppLayout";
import { cn } from "@/lib/utils";

interface ChatInterfaceProps {
  chat?: Chat;
  onSendMessage: (content: string, files?: File[]) => void;
  onNewChat: () => void;
  loading?: boolean;
}

export const ChatInterface = ({ chat, onSendMessage, onNewChat, loading }: ChatInterfaceProps) => {
  const wrapperRef = useRef<HTMLDivElement>(null);
  const scrollToBottom = () => {
    const viewport = wrapperRef.current?.querySelector('[data-radix-scroll-area-viewport]') as HTMLElement | null;
    if (viewport) {
      viewport.scrollTop = viewport.scrollHeight;
    } else {
      window.scrollTo({ top: document.body.scrollHeight, behavior: 'auto' });
    }
  };

  useEffect(() => {
    requestAnimationFrame(scrollToBottom);
  }, [chat?.messages.length]);
  // Also scroll on content updates inside the last message for streaming
  useEffect(() => {
    const last = chat?.messages && chat.messages[chat.messages.length - 1];
    if (last && last.type === 'assistant') requestAnimationFrame(scrollToBottom);
  }, [chat?.messages && chat.messages.length ? chat.messages[chat.messages.length - 1].content : undefined]);
  if (!chat) {
    return (
      <div className="flex-1 flex flex-col items-center justify-center bg-chat-bg text-center p-8">
        <div className="max-w-md space-y-6">
          <div className="w-16 h-16 bg-gradient-primary rounded-2xl flex items-center justify-center mx-auto">
            <Bot className="w-8 h-8 text-white" />
          </div>
          <div>
            <h1 className="text-2xl font-semibold mb-2">AI Assistant</h1>
            <p className="text-muted-foreground">
              Start a conversation with your AI assistant. Upload files, ask questions, and get intelligent responses.
            </p>
          </div>
          <button
            onClick={onNewChat}
            className="px-6 py-3 bg-gradient-primary text-white rounded-lg hover:opacity-80 transition-opacity"
          >
            Start New Chat
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="flex-1 min-h-0 flex flex-col bg-chat-bg overflow-y-auto">
      {/* Messages */}
      <div ref={wrapperRef} className="flex-1 overflow-y-auto">
      <ScrollArea className="h-full p-4" type="auto">
        <div className="max-w-4xl mx-auto space-y-6">
          {chat.messages.map((message) => (
            <div
              key={message.id}
              className={cn(
                "flex gap-4",
                message.type === 'user' ? "justify-end" : "justify-start"
              )}
            >
              {message.type === 'assistant' && (
                <div className="w-8 h-8 bg-message-assistant rounded-full flex items-center justify-center flex-shrink-0">
                  <Bot className="w-4 h-4" />
                </div>
              )}
              
              <div
                className={cn(
                  "max-w-[70%] rounded-2xl px-4 py-3",
                  message.type === 'user'
                    ? "bg-message-user text-white"
                    : "bg-message-assistant"
                )}
              >
                {message.type === 'assistant' && !message.content ? (
                  <div className="flex items-center gap-1 text-sm">
                    <span className="sr-only">Generating</span>
                    <div className="flex items-center gap-1 text-foreground/80">
                      <span className="w-2 h-2 rounded-full bg-current animate-bounce" style={{ animationDelay: '0ms' }} />
                      <span className="w-2 h-2 rounded-full bg-current animate-bounce" style={{ animationDelay: '150ms' }} />
                      <span className="w-2 h-2 rounded-full bg-current animate-bounce" style={{ animationDelay: '300ms' }} />
                    </div>
                  </div>
                ) : (
                  <p className="text-sm leading-relaxed whitespace-pre-wrap">{message.content}</p>
                )}
                {message.files && message.files.length > 0 && (
                  <div className="mt-2 space-y-1">
                    {message.files.map((file, index) => (
                      <div
                        key={index}
                        className="text-xs opacity-75 bg-white/10 rounded px-2 py-1"
                      >
                        📎 {file.name}
                      </div>
                    ))}
                  </div>
                )}
                <p className="text-xs opacity-50 mt-2">
                  {message.timestamp.toLocaleTimeString()}
                </p>
              </div>

              {message.type === 'user' && (
                <div className="w-8 h-8 bg-message-user rounded-full flex items-center justify-center flex-shrink-0">
                  <User className="w-4 h-4 text-white" />
                </div>
              )}
            </div>
          ))}
          <div />
        </div>
      </ScrollArea>
      </div>

      {/* Input */}
      <div className="border-t border-border p-4">
        <div className="max-w-4xl mx-auto">
          <ChatInput onSend={onSendMessage} />
        </div>
      </div>
    </div>
  );
};