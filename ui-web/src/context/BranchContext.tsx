import React, { createContext, useContext, useState, useEffect, useCallback, useMemo } from "react"
import { api, type Branch } from "../api"
import { useAuth } from "./AuthContext"

interface BranchContextType {
  branches: Branch[]
  selectedBranchId: string // "all" | branch.id
  selectedBranch: Branch | null
  setSelectedBranchId: (id: string) => void
  isConsolidated: boolean
  loading: boolean
  refreshBranches: () => Promise<void>
}

const BranchContext = createContext<BranchContextType | undefined>(undefined)

export function BranchProvider({ children }: { children: React.ReactNode }) {
  const [branches, setBranches] = useState<Branch[]>([])
  const [selectedBranchId, setSelectedBranchIdState] = useState<string>(() => {
    return localStorage.getItem("intelimarket_selected_branch_id") || "all"
  })
  const [loading, setLoading] = useState(false)

  const { user } = useAuth()

  const refreshBranches = useCallback(async () => {
    if (!user) return
    setLoading(true)
    try {
      const res = await api.branches.list()
      if (res && Array.isArray(res) && res.length > 0) {
        setBranches(res)
      }
    } catch {
      // sin sucursales: la pantalla muestra "todas"
    } finally {
      setLoading(false)
    }
  }, [user])

  useEffect(() => {
    if (user) {
      refreshBranches()
    }
  }, [user, refreshBranches])

  const setSelectedBranchId = useCallback((id: string) => {
    setSelectedBranchIdState(id)
    localStorage.setItem("intelimarket_selected_branch_id", id)
  }, [])

  const selectedBranch = useMemo(() => {
    if (selectedBranchId === "all") return null
    return branches.find(b => b.id === selectedBranchId) || null
  }, [branches, selectedBranchId])

  const isConsolidated = selectedBranchId === "all"

  const value = useMemo(() => ({
    branches,
    selectedBranchId,
    selectedBranch,
    setSelectedBranchId,
    isConsolidated,
    loading,
    refreshBranches
  }), [branches, selectedBranchId, selectedBranch, setSelectedBranchId, isConsolidated, loading, refreshBranches])

  return (
    <BranchContext.Provider value={value}>
      {children}
    </BranchContext.Provider>
  )
}

export function useBranch() {
  const context = useContext(BranchContext)
  if (!context) {
    throw new Error("useBranch must be used within a BranchProvider")
  }
  return context
}
