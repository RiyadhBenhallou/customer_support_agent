import { useCallback, useEffect, useState, type FormEvent } from "react"
import {
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  LogOut,
  Mail,
  MessageSquare,
  Play,
  RefreshCw,
  Send,
  Trash2,
  Upload,
  XCircle,
} from "lucide-react"

import {
  api,
  type AdminOverview,
  type EscalationItem,
  type KnowledgeChunk,
  type ProcessedEmail,
} from "@/lib/api"
import { ThemeToggle } from "@/components/theme-toggle"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Separator } from "@/components/ui/separator"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { Textarea } from "@/components/ui/textarea"

type DashboardViewProps = {
  username: string
  onLogout: () => void
}

const EMAIL_FILTERS = [
  { label: "All", value: "" },
  { label: "Processed", value: "processed" },
  { label: "Escalated", value: "escalated" },
  { label: "Failed", value: "failed" },
  { label: "Unrelated", value: "ignored_unrelated" },
  { label: "Automated", value: "ignored_automated" },
]

function statusVariant(
  status: string
): "default" | "secondary" | "destructive" | "outline" {
  if (status === "processed") return "default"
  if (status === "escalated" || status === "failed") return "destructive"
  return "secondary"
}

function formatTime(iso: string | null | undefined): string {
  if (!iso) return "—"
  return iso.slice(0, 19).replace("T", " ")
}

export function DashboardView({ username, onLogout }: DashboardViewProps) {
  const [overview, setOverview] = useState<AdminOverview | null>(null)
  const [emails, setEmails] = useState<ProcessedEmail[]>([])
  const [emailFilter, setEmailFilter] = useState("")
  const [selectedEmail, setSelectedEmail] = useState<ProcessedEmail | null>(
    null
  )
  const [escalations, setEscalations] = useState<EscalationItem[]>([])
  const [chunks, setChunks] = useState<KnowledgeChunk[]>([])
  const [loading, setLoading] = useState(true)
  const [polling, setPolling] = useState(false)
  const [banner, setBanner] = useState<string | null>(null)

  // Knowledge base form state
  const [kbTitle, setKbTitle] = useState("")
  const [kbContent, setKbContent] = useState("")
  const [kbFile, setKbFile] = useState<File | null>(null)
  const [kbBusy, setKbBusy] = useState(false)

  // Chat test state
  const [chatSessionId, setChatSessionId] = useState<string | undefined>()
  const [chatInput, setChatInput] = useState("")
  const [chatBusy, setChatBusy] = useState(false)
  const [chatHistory, setChatHistory] = useState<
    {
      role: "user" | "assistant"
      text: string
      tools?: { tool_name: string; args: unknown }[]
    }[]
  >([])

  const loadAll = useCallback(
    async (activeFilter = emailFilter) => {
      setLoading(true)
      try {
        const [ov, em, esc, kb] = await Promise.all([
          api.overview(onLogout),
          api.emails(activeFilter || undefined, onLogout),
          api.escalations(onLogout),
          api.knowledge(onLogout),
        ])
        setOverview(ov)
        setEmails(em.emails)
        setEscalations(esc.escalations)
        setChunks(kb.chunks)
      } catch (err) {
        setBanner(err instanceof Error ? err.message : "Failed to load data.")
      } finally {
        setLoading(false)
      }
    },
    [emailFilter, onLogout]
  )

  useEffect(() => {
    void loadAll()
  }, [loadAll])

  async function handleFilterChange(nextFilter: string) {
    setEmailFilter(nextFilter)
    try {
      const res = await api.emails(nextFilter || undefined, onLogout)
      setEmails(res.emails)
    } catch (err) {
      setBanner(err instanceof Error ? err.message : "Failed to filter emails.")
    }
  }

  async function handlePollNow() {
    setPolling(true)
    setBanner(null)
    try {
      const summary = await api.pollOnce(onLogout)
      setBanner(`Poll completed: ${JSON.stringify(summary)}`)
      await loadAll()
    } catch (err) {
      setBanner(err instanceof Error ? err.message : "Poll failed.")
    } finally {
      setPolling(false)
    }
  }

  async function handleUploadFile(e: FormEvent) {
    e.preventDefault()
    if (!kbFile) return
    setKbBusy(true)
    setBanner(null)
    try {
      const res = await api.uploadKnowledge(kbFile, kbTitle, onLogout)
      setBanner(`Indexed ${res.filename} (${res.chunks_indexed} chunk(s)).`)
      setKbFile(null)
      setKbTitle("")
      await loadAll()
    } catch (err) {
      setBanner(err instanceof Error ? err.message : "Upload failed.")
    } finally {
      setKbBusy(false)
    }
  }

  async function handleAddText(e: FormEvent) {
    e.preventDefault()
    if (!kbContent.trim()) return
    setKbBusy(true)
    setBanner(null)
    try {
      const res = await api.addKnowledge(
        { title: kbTitle.trim() || undefined, content: kbContent.trim() },
        onLogout
      )
      setBanner(`Indexed ${res.chunks_indexed} chunk(s).`)
      setKbTitle("")
      setKbContent("")
      await loadAll()
    } catch (err) {
      setBanner(err instanceof Error ? err.message : "Indexing failed.")
    } finally {
      setKbBusy(false)
    }
  }

  async function handleDeleteChunk(id: number) {
    try {
      await api.deleteKnowledge(id, onLogout)
      setChunks((prev) => prev.filter((c) => c.id !== id))
    } catch (err) {
      setBanner(err instanceof Error ? err.message : "Delete failed.")
    }
  }

  async function handleSendChat(e: FormEvent) {
    e.preventDefault()
    const msg = chatInput.trim()
    if (!msg || chatBusy) return
    setChatInput("")
    setChatHistory((prev) => [...prev, { role: "user", text: msg }])
    setChatBusy(true)
    try {
      const res = await api.chat(
        { message: msg, session_id: chatSessionId },
        onLogout
      )
      setChatSessionId(res.session_id)
      setChatHistory((prev) => [
        ...prev,
        { role: "assistant", text: res.reply, tools: res.tool_calls },
      ])
    } catch (err) {
      setChatHistory((prev) => [
        ...prev,
        {
          role: "assistant",
          text: err instanceof Error ? err.message : "Chat request failed.",
        },
      ])
    } finally {
      setChatBusy(false)
    }
  }

  const counts = overview?.stats.email_counts ?? {}
  const processedCount = counts.processed ?? 0
  const escalatedCount = counts.escalated ?? 0
  const failedCount = counts.failed ?? 0
  const ignoredCount =
    (counts.ignored_unrelated ?? 0) +
    (counts.ignored_automated ?? 0) +
    (counts.skipped_sent ?? 0)

  return (
    <div className="bg-background text-foreground min-h-svh">
      {/* Minimal top bar */}
      <header className="border-border/60 bg-background/95 sticky top-0 z-10 border-b backdrop-blur">
        <div className="mx-auto flex h-14 max-w-6xl items-center justify-between px-4 sm:px-6">
          <div className="flex items-center gap-3">
            <span className="text-sm font-semibold tracking-tight">
              Support Agent
            </span>
            <Badge variant={overview?.poller.running ? "default" : "secondary"}>
              {overview?.poller.running ? "Poller running" : "Poller idle"}
            </Badge>
          </div>

          <div className="flex items-center gap-2">
            <span className="text-muted-foreground hidden text-xs sm:inline">
              {username}
            </span>
            <Button
              variant="ghost"
              size="icon"
              aria-label="Refresh data"
              onClick={() => void loadAll()}
              disabled={loading}
            >
              <RefreshCw
                className={`size-4 ${loading ? "animate-spin" : ""}`}
              />
            </Button>
            <ThemeToggle />
            <Button
              variant="ghost"
              size="sm"
              onClick={onLogout}
              className="gap-1.5"
            >
              <LogOut className="size-3.5" />
              <span className="hidden sm:inline">Sign out</span>
            </Button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-6xl space-y-6 px-4 py-6 sm:px-6">
        {banner && (
          <div className="border-border bg-muted/40 flex items-center justify-between rounded-lg border px-4 py-2.5 text-sm">
            <span className="truncate">{banner}</span>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => setBanner(null)}
              className="ml-2 h-7 px-2 text-xs"
            >
              Dismiss
            </Button>
          </div>
        )}

        {/* KPI Cards */}
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <Card className="border-border/60 shadow-none">
            <CardHeader className="flex flex-row items-center justify-between pb-2">
              <CardTitle className="text-muted-foreground text-xs font-medium">
                Processed
              </CardTitle>
              <CheckCircle2 className="text-muted-foreground size-4" />
            </CardHeader>
            <CardContent>
              <div className="text-2xl font-semibold tracking-tight">
                {processedCount}
              </div>
              <p className="text-muted-foreground mt-1 text-xs">
                Replied via Gmail MCP
              </p>
            </CardContent>
          </Card>

          <Card className="border-border/60 shadow-none">
            <CardHeader className="flex flex-row items-center justify-between pb-2">
              <CardTitle className="text-muted-foreground text-xs font-medium">
                Escalated
              </CardTitle>
              <AlertTriangle className="text-muted-foreground size-4" />
            </CardHeader>
            <CardContent>
              <div className="text-2xl font-semibold tracking-tight">
                {escalatedCount}
              </div>
              <p className="text-muted-foreground mt-1 text-xs">
                {overview?.stats.escalation_count ?? 0} total Slack alerts
              </p>
            </CardContent>
          </Card>

          <Card className="border-border/60 shadow-none">
            <CardHeader className="flex flex-row items-center justify-between pb-2">
              <CardTitle className="text-muted-foreground text-xs font-medium">
                Ignored / Skipped
              </CardTitle>
              <Mail className="text-muted-foreground size-4" />
            </CardHeader>
            <CardContent>
              <div className="text-2xl font-semibold tracking-tight">
                {ignoredCount}
              </div>
              <p className="text-muted-foreground mt-1 text-xs">
                Unrelated, automated, or sent
              </p>
            </CardContent>
          </Card>

          <Card className="border-border/60 shadow-none">
            <CardHeader className="flex flex-row items-center justify-between pb-2">
              <CardTitle className="text-muted-foreground text-xs font-medium">
                Failed / KB
              </CardTitle>
              <XCircle className="text-muted-foreground size-4" />
            </CardHeader>
            <CardContent>
              <div className="text-2xl font-semibold tracking-tight">
                {failedCount}{" "}
                <span className="text-muted-foreground text-sm font-normal">
                  / {overview?.stats.knowledge_chunk_count ?? 0} chunks
                </span>
              </div>
              <p className="text-muted-foreground mt-1 text-xs">
                Failed runs / indexed KB chunks
              </p>
            </CardContent>
          </Card>
        </div>

        {/* Compact Status & Poller Bar */}
        <Card className="border-border/60 shadow-none">
          <CardContent className="flex flex-col gap-3 py-4 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <Badge variant="outline">{overview?.model ?? "loading..."}</Badge>
              <Badge
                variant={overview?.google_authenticated ? "secondary" : "destructive"}
              >
                Gmail {overview?.google_authenticated ? "Connected" : "Unauthenticated"}
              </Badge>
              <Badge variant={overview?.slack_configured ? "secondary" : "outline"}>
                Slack {overview?.slack_configured ? "Ready" : "Off"}
              </Badge>
              <Badge
                variant={overview?.database_configured ? "secondary" : "destructive"}
              >
                Postgres {overview?.database_configured ? "Connected" : "Off"}
              </Badge>
              <span className="text-muted-foreground">
                Every {overview?.poller.interval_seconds ?? 60}s ·{" "}
                <code>{overview?.poller.query ?? "in:inbox is:unread"}</code>
              </span>
            </div>

            <Button
              size="sm"
              onClick={() => void handlePollNow()}
              disabled={polling}
              className="gap-1.5 self-start sm:self-auto"
            >
              <Play className="size-3.5" />
              {polling ? "Polling..." : "Poll inbox now"}
            </Button>
          </CardContent>
        </Card>

        {/* Main Workspace Tabs */}
        <Tabs defaultValue="emails" className="space-y-4">
          <TabsList>
            <TabsTrigger value="emails" className="gap-1.5">
              <Mail className="size-3.5" />
              Emails
            </TabsTrigger>
            <TabsTrigger value="escalations" className="gap-1.5">
              <AlertTriangle className="size-3.5" />
              Escalations
            </TabsTrigger>
            <TabsTrigger value="knowledge" className="gap-1.5">
              <BookOpen className="size-3.5" />
              Knowledge Base
            </TabsTrigger>
            <TabsTrigger value="chat" className="gap-1.5">
              <MessageSquare className="size-3.5" />
              Test Agent
            </TabsTrigger>
          </TabsList>

          {/* Emails Tab */}
          <TabsContent value="emails" className="space-y-4">
            <div className="flex flex-wrap gap-1.5">
              {EMAIL_FILTERS.map((f) => (
                <Button
                  key={f.value || "all"}
                  size="sm"
                  variant={emailFilter === f.value ? "default" : "outline"}
                  onClick={() => void handleFilterChange(f.value)}
                  className="h-7 text-xs"
                >
                  {f.label}
                </Button>
              ))}
            </div>

            <Card className="border-border/60 shadow-none">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead className="w-40">Time</TableHead>
                    <TableHead className="w-36">Status</TableHead>
                    <TableHead>Sender</TableHead>
                    <TableHead>Subject</TableHead>
                    <TableHead>Reason / Summary</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {emails.length === 0 ? (
                    <TableRow>
                      <TableCell
                        colSpan={5}
                        className="text-muted-foreground py-8 text-center text-sm"
                      >
                        No email records found.
                      </TableCell>
                    </TableRow>
                  ) : (
                    emails.map((em) => (
                      <TableRow
                        key={em.message_id}
                        className="cursor-pointer"
                        onClick={() => setSelectedEmail(em)}
                      >
                        <TableCell className="text-muted-foreground font-mono text-xs">
                          {formatTime(em.processed_at)}
                        </TableCell>
                        <TableCell>
                          <Badge variant={statusVariant(em.status)}>
                            {em.status}
                          </Badge>
                        </TableCell>
                        <TableCell className="max-w-44 truncate text-sm">
                          {em.sender || "—"}
                        </TableCell>
                        <TableCell className="max-w-52 truncate text-sm font-medium">
                          {em.subject || "(no subject)"}
                        </TableCell>
                        <TableCell className="text-muted-foreground max-w-xs truncate text-xs">
                          {em.summary || "—"}
                        </TableCell>
                      </TableRow>
                    ))
                  )}
                </TableBody>
              </Table>
            </Card>
          </TabsContent>

          {/* Escalations Tab */}
          <TabsContent value="escalations">
            <Card className="border-border/60 shadow-none">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead className="w-40">Time</TableHead>
                    <TableHead>Customer</TableHead>
                    <TableHead>Subject</TableHead>
                    <TableHead>Reason</TableHead>
                    <TableHead className="w-24">Slack</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {escalations.length === 0 ? (
                    <TableRow>
                      <TableCell
                        colSpan={5}
                        className="text-muted-foreground py-8 text-center text-sm"
                      >
                        No escalations recorded yet.
                      </TableCell>
                    </TableRow>
                  ) : (
                    escalations.map((esc) => (
                      <TableRow key={esc.id}>
                        <TableCell className="text-muted-foreground font-mono text-xs">
                          {formatTime(esc.created_at)}
                        </TableCell>
                        <TableCell className="text-sm">
                          {esc.customer_email || "—"}
                        </TableCell>
                        <TableCell className="text-sm font-medium">
                          {esc.subject || "(no subject)"}
                        </TableCell>
                        <TableCell className="text-muted-foreground max-w-md text-xs">
                          {esc.reason}
                        </TableCell>
                        <TableCell>
                          <Badge
                            variant={
                              esc.slack_notified ? "default" : "secondary"
                            }
                          >
                            {esc.slack_notified ? "Sent" : "Local"}
                          </Badge>
                        </TableCell>
                      </TableRow>
                    ))
                  )}
                </TableBody>
              </Table>
            </Card>
          </TabsContent>

          {/* Knowledge Base Tab */}
          <TabsContent value="knowledge" className="space-y-4">
            <div className="grid gap-4 md:grid-cols-2">
              <Card className="border-border/60 shadow-none">
                <CardHeader className="pb-3">
                  <CardTitle className="text-base">Upload file</CardTitle>
                  <CardDescription>
                    Supports .txt, .md, .pdf, .csv, and .json (auto-chunked).
                  </CardDescription>
                </CardHeader>
                <CardContent>
                  <form onSubmit={handleUploadFile} className="space-y-3">
                    <div className="space-y-1.5">
                      <Label htmlFor="kb-upload-title">Title (optional)</Label>
                      <Input
                        id="kb-upload-title"
                        value={kbTitle}
                        onChange={(e) => setKbTitle(e.target.value)}
                        placeholder="e.g. Shipping Policy"
                      />
                    </div>
                    <div className="space-y-1.5">
                      <Label htmlFor="kb-file">File</Label>
                      <Input
                        id="kb-file"
                        type="file"
                        accept=".txt,.md,.pdf,.csv,.json"
                        onChange={(e) =>
                          setKbFile(e.target.files?.[0] ?? null)
                        }
                      />
                    </div>
                    <Button
                      type="submit"
                      size="sm"
                      disabled={!kbFile || kbBusy}
                      className="gap-1.5"
                    >
                      <Upload className="size-3.5" />
                      {kbBusy ? "Indexing..." : "Upload & index"}
                    </Button>
                  </form>
                </CardContent>
              </Card>

              <Card className="border-border/60 shadow-none">
                <CardHeader className="pb-3">
                  <CardTitle className="text-base">Add text article</CardTitle>
                  <CardDescription>
                    Paste FAQ or policy text directly into pgvector.
                  </CardDescription>
                </CardHeader>
                <CardContent>
                  <form onSubmit={handleAddText} className="space-y-3">
                    <div className="space-y-1.5">
                      <Label htmlFor="kb-text-title">Title (optional)</Label>
                      <Input
                        id="kb-text-title"
                        value={kbTitle}
                        onChange={(e) => setKbTitle(e.target.value)}
                        placeholder="e.g. Refund Rules"
                      />
                    </div>
                    <div className="space-y-1.5">
                      <Label htmlFor="kb-content">Content</Label>
                      <Textarea
                        id="kb-content"
                        rows={3}
                        value={kbContent}
                        onChange={(e) => setKbContent(e.target.value)}
                        placeholder="Enter knowledge base text..."
                      />
                    </div>
                    <Button
                      type="submit"
                      size="sm"
                      disabled={!kbContent.trim() || kbBusy}
                    >
                      {kbBusy ? "Indexing..." : "Index text"}
                    </Button>
                  </form>
                </CardContent>
              </Card>
            </div>

            <Card className="border-border/60 shadow-none">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead className="w-16">ID</TableHead>
                    <TableHead className="w-44">Title</TableHead>
                    <TableHead className="w-36">Source</TableHead>
                    <TableHead>Content</TableHead>
                    <TableHead className="w-16 text-right">Action</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {chunks.length === 0 ? (
                    <TableRow>
                      <TableCell
                        colSpan={5}
                        className="text-muted-foreground py-8 text-center text-sm"
                      >
                        No knowledge chunks indexed yet.
                      </TableCell>
                    </TableRow>
                  ) : (
                    chunks.map((c) => (
                      <TableRow key={c.id}>
                        <TableCell className="text-muted-foreground font-mono text-xs">
                          #{c.id}
                        </TableCell>
                        <TableCell className="text-sm font-medium">
                          {c.title || "—"}
                        </TableCell>
                        <TableCell className="text-muted-foreground text-xs">
                          {c.source || "manual"}
                        </TableCell>
                        <TableCell className="text-muted-foreground max-w-md truncate text-xs">
                          {c.content}
                        </TableCell>
                        <TableCell className="text-right">
                          <Button
                            variant="ghost"
                            size="icon"
                            aria-label={`Delete chunk ${c.id}`}
                            onClick={() => void handleDeleteChunk(c.id)}
                          >
                            <Trash2 className="text-muted-foreground size-4" />
                          </Button>
                        </TableCell>
                      </TableRow>
                    ))
                  )}
                </TableBody>
              </Table>
            </Card>
          </TabsContent>

          {/* Test Agent Tab */}
          <TabsContent value="chat">
            <Card className="border-border/60 shadow-none">
              <CardHeader className="flex flex-row items-center justify-between pb-3">
                <div>
                  <CardTitle className="text-base">Test agent</CardTitle>
                  <CardDescription>
                    Send a test prompt directly to the configured PydanticAI
                    agent.
                  </CardDescription>
                </div>
                {chatHistory.length > 0 && (
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => {
                      setChatHistory([])
                      setChatSessionId(undefined)
                    }}
                  >
                    Clear
                  </Button>
                )}
              </CardHeader>
              <Separator />
              <CardContent className="space-y-4 pt-4">
                <div className="max-h-96 space-y-3 overflow-y-auto">
                  {chatHistory.length === 0 ? (
                    <p className="text-muted-foreground py-8 text-center text-sm">
                      Ask a question to test KB retrieval or escalation.
                    </p>
                  ) : (
                    chatHistory.map((item, idx) => (
                      <div
                        key={idx}
                        className={`rounded-lg p-3 text-sm ${
                          item.role === "user"
                            ? "bg-primary text-primary-foreground ml-auto max-w-xl"
                            : "bg-muted/60 mr-auto max-w-2xl"
                        }`}
                      >
                        {item.tools && item.tools.length > 0 && (
                          <div className="mb-2 flex flex-wrap gap-1">
                            {item.tools.map((t, tIdx) => (
                              <Badge
                                key={tIdx}
                                variant="outline"
                                className="text-[11px]"
                              >
                                {t.tool_name}
                              </Badge>
                            ))}
                          </div>
                        )}
                        <p className="whitespace-pre-wrap">{item.text}</p>
                      </div>
                    ))
                  )}
                </div>

                <form onSubmit={handleSendChat} className="flex gap-2">
                  <Input
                    value={chatInput}
                    onChange={(e) => setChatInput(e.target.value)}
                    placeholder="Ask the support agent..."
                    disabled={chatBusy}
                  />
                  <Button
                    type="submit"
                    disabled={!chatInput.trim() || chatBusy}
                    className="gap-1.5"
                  >
                    <Send className="size-3.5" />
                    {chatBusy ? "Sending..." : "Send"}
                  </Button>
                </form>
              </CardContent>
            </Card>
          </TabsContent>
        </Tabs>
      </main>

      {/* Email Detail Dialog */}
      <Dialog
        open={selectedEmail !== null}
        onOpenChange={(open) => {
          if (!open) setSelectedEmail(null)
        }}
      >
        <DialogContent className="max-w-lg">
          <DialogHeader>
            <DialogTitle>
              {selectedEmail?.subject || "(no subject)"}
            </DialogTitle>
            <DialogDescription>
              From {selectedEmail?.sender || "unknown"} ·{" "}
              {formatTime(selectedEmail?.processed_at)}
            </DialogDescription>
          </DialogHeader>
          {selectedEmail && (
            <div className="space-y-3 text-sm">
              <div className="flex items-center gap-2">
                <Badge variant={statusVariant(selectedEmail.status)}>
                  {selectedEmail.status}
                </Badge>
                <span className="text-muted-foreground font-mono text-xs">
                  msg: {selectedEmail.message_id}
                </span>
              </div>
              <div className="bg-muted/50 rounded-md p-3">
                <p className="text-muted-foreground mb-1 text-xs font-medium">
                  Reason / Summary
                </p>
                <p className="whitespace-pre-wrap text-sm">
                  {selectedEmail.summary || "No summary recorded."}
                </p>
              </div>
            </div>
          )}
        </DialogContent>
      </Dialog>
    </div>
  )
}
