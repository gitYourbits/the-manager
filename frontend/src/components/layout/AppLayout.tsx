import { useEffect, useState } from "react";
import { useAuth } from "@/lib/auth";
import { useToast } from "@/hooks/use-toast";
import { ChatSidebar } from "../chat/ChatSidebar";
import { ChatInterface } from "../chat/ChatInterface";
import { SettingsPanel } from "../settings/SettingsPanel";

export interface Message {
  id: string;
  content: string;
  type: 'user' | 'assistant';
  timestamp: Date;
  files?: File[];
}

export interface Chat {
  id: string;
  title: string;
  messages: Message[];
  lastActivity: Date;
}

export const AppLayout = () => {
  const { api, user } = useAuth();
  const { toast } = useToast();
  const [chats, setChats] = useState<Chat[]>([]);
  const [activeChat, setActiveChat] = useState<string | null>(null);
  const [showSettings, setShowSettings] = useState(false);
  const [loading, setLoading] = useState(false);

  // Load conversations for authenticated users
  useEffect(() => {
    const load = async () => {
      if (!user) {
        setChats([]);
        setActiveChat(null);
        return;
      }
      try {
        const list = await api.listConversations();
        const convs: Chat[] = list.map((c: any) => ({ id: c.id, title: c.title || 'Chat', messages: [], lastActivity: new Date(c.updated_at || c.created_at) }));
        setChats(convs);
        if (convs.length > 0) setActiveChat(convs[0].id);
      } catch (e: any) {
        toast({ title: 'Failed to load conversations', description: e?.message || 'Unknown error', variant: 'destructive' });
      }
    };
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user?.id]);

  // Hydrate selected conversation messages on selection
  useEffect(() => {
    const hydrate = async () => {
      if (!user || !activeChat) return;
      try {
        const conv = await api.getConversation(activeChat);
        const msgs: Message[] = (conv.messages || []).map((m: any) => ({
          id: m.id,
          content: m.content,
          type: m.role === 'assistant' ? 'assistant' : 'user',
          timestamp: new Date(m.created_at),
        }));
        setChats(prev => prev.map(c => c.id === activeChat ? { ...c, title: conv.title || c.title, messages: msgs, lastActivity: new Date(conv.updated_at || conv.created_at) } : c));
      } catch (e: any) {
        // non-fatal
      }
    };
    void hydrate();
  }, [activeChat, user?.id]);

  const createNewChat = () => {
    const doCreate = async () => {
      try {
        if (user) {
          const created = await api.createConversation('New Chat');
          const newChat: Chat = { id: created.id, title: created.title || 'New Chat', messages: [], lastActivity: new Date() };
          setChats(prev => [newChat, ...prev]);
          setActiveChat(newChat.id);
        } else {
          const newChat: Chat = { id: Date.now().toString(), title: 'New Chat (local)', messages: [], lastActivity: new Date() };
          setChats(prev => [newChat, ...prev]);
          setActiveChat(newChat.id);
        }
      } catch (e: any) {
        toast({ title: 'Failed to create chat', description: e?.message || 'Unknown error', variant: 'destructive' });
      }
    };
    void doCreate();
  };

  const deleteChat = (chatId: string) => {
    const doDelete = async () => {
      try {
        if (user) {
          const base = (import.meta.env.VITE_API_BASE_URL && import.meta.env.VITE_API_BASE_URL.trim()) || '/api';
          await fetch(`${base}/conversations/${chatId}/`, {
            method: 'DELETE',
            headers: { 'Authorization': `Bearer ${localStorage.getItem('accessToken') || ''}` },
          });
        }
      } catch {}
      setChats(prev => prev.filter(chat => chat.id !== chatId));
      if (activeChat === chatId) {
        setActiveChat(null);
      }
    };
    void doDelete();
  };

  const addMessage = async (content: string, files?: File[], mode?: 'personal' | 'global' | 'blended') => {
    if (!activeChat) return;

    const userMessage: Message = {
      id: Date.now().toString(),
      content,
      type: 'user',
      timestamp: new Date(),
      files,
    };

    setChats(prev => prev.map(chat => 
      chat.id === activeChat 
        ? { 
            ...chat, 
            messages: [...chat.messages, userMessage],
            lastActivity: new Date(),
            // Keep title unchanged here; we'll set it after first assistant reply and persist on server
            title: chat.title
          }
        : chat
    ));

    // If files attached, enqueue uploads to personal KB (non-blocking)
    if (files && files.length > 0) {
      try {
        await Promise.all(
          files.map((file) => api.uploadDoc({ file, scope: 'personal', metadata: {}, tags: [] }))
        );
        toast({ title: 'Uploads queued', description: `${files.length} file(s) will be indexed shortly.` });
      } catch (e: any) {
        toast({ title: 'File upload failed', description: e?.message || 'Unknown error', variant: 'destructive' });
      }
    }

    // Call backend streaming endpoint
    try {
      setLoading(true);
      const assistantId = (Date.now() + 1).toString();
      // Add or reuse last assistant placeholder if exists and is empty to avoid DOM churn
      setChats(prev => prev.map(chat => {
        if (chat.id !== activeChat) return chat;
        const msgs = chat.messages;
        const last = msgs[msgs.length - 1];
        if (last && last.type === 'assistant' && !last.content) return chat;
        return { ...chat, messages: [...msgs, { id: assistantId, content: "", type: 'assistant', timestamp: new Date() }] };
      }));
      let acc = "";
      let scheduled = false;
      const flush = () => {
        setChats(prev => prev.map(chat => {
          if (chat.id !== activeChat) return chat;
          const msgs = chat.messages;
          if (msgs.length === 0) return chat;
          const updated = msgs.map((m, idx) => (idx === msgs.length - 1 && m.type === 'assistant') ? { ...m, content: acc } : m);
          return { ...chat, messages: updated };
        }));
        scheduled = false;
      };
      await api.streamQuery(content, {
        mode: mode || 'blended',
        conversation_id: user ? activeChat : undefined,
        onChunk: (t: string) => {
          acc += t;
          if (!scheduled) {
            scheduled = true;
            if (typeof requestAnimationFrame !== 'undefined') requestAnimationFrame(flush); else setTimeout(flush, 16);
          }
        },
      });
      // Ensure final flush and scroll after stream completion
      flush();
      setTimeout(() => window.scrollTo({ top: document.body.scrollHeight, behavior: 'auto' }), 0);
      // After stream completes, if this chat still has no title, set a local title once based on the user's first message
      setChats(prev => prev.map(chat => chat.id === activeChat ? { ...chat, title: chat.title || (content.slice(0, 30) + (content.length > 30 ? '...' : '')) } : chat));
    } catch (e: any) {
      toast({ title: 'Query failed', description: e?.message || 'Unknown error', variant: 'destructive' });
    } finally {
      setLoading(false);
    }
  };

  const currentChat = chats.find(chat => chat.id === activeChat);

  return (
    <div className="h-screen bg-background flex overflow-hidden">
      <ChatSidebar
        chats={chats}
        activeChat={activeChat}
        onSelectChat={setActiveChat}
        onNewChat={createNewChat}
        onDeleteChat={deleteChat}
        onOpenSettings={() => setShowSettings(true)}
      />
      
      <div className="flex-1 flex flex-col">
        <ChatInterface
          chat={currentChat}
          onSendMessage={addMessage}
          onNewChat={createNewChat}
          loading={loading}
        />
      </div>

      {showSettings && (
        <SettingsPanel onClose={() => setShowSettings(false)} />
      )}
    </div>
  );
};