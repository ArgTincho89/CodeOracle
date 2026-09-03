# CodeOracle QA Oracle — Detailed Specifications (All 5 Phases)

**Document ID**: `sdd/qa-oracle-code-impact-v1/spec`  
**Status**: Formal Specification (Ready for Design & Implementation)  
**Date**: 2026-09-01  
**Version**: 1.0  
**Reference**: [proposal.md](proposal.md)

---

## 1. Introduction

CodeOracle QA Oracle is a five-phase integrated system that transforms QA from manual guesswork to algorithmic precision. Given a code branch with N commits, the system:

1. **Phase 1** detects which functions changed (AST-level diffing) and computes transitive impact (BFS closure over the dependency graph)
2. **Phase 2** classifies changes as breaking/compatible/deprecated and detects external API mutations
3. **Phase 3** generates ranked test recommendations with confidence scores, learning from historical defect patterns
4. **Phase 4** enables multi-environment comparison (INT→PRE→PRO) for promotion decisions
5. **Phase 5** provides React dashboard UI and Markdown export for QA integration with Jira/Confluence

All five phases ship in v1.0 as an integrated system (not incremental releases). The system is **advisory only** — it generates recommendations without blocking PRs.

**Scope of This Specification**:
- Exact algorithms (pseudo-code) for diff, AST parsing, BFS traversal, confidence scoring
- Complete API contracts (request/response JSON schemas with examples)
- SQL DDL for persistent data model
- Error handling scenarios and recovery strategies
- Testable success criteria (measurable, not subjective)
- Worked examples with real numbers and edge cases

**Cross-Phase Dependencies**:
```
Phase 1 (Impact) → Phase 2 (Contract Analysis) → Phase 3 (Test Recs)
                                                    ↓
                                              Phase 4 (Env Compare)
                                                    ↓
                                              Phase 5 (Dashboard)
```

Phase 1 is the foundation; phases 2-5 depend on Phase 1's output. All phases must persist to a common data model (see Section 7).

---

## 2. Phase 1 Specification: Branch Diff Analysis & Impact Propagation

### 2.1 Overview & Contracts

**Input Contract**:
```json
{
  "project_id": "string (required)",
  "branch": "string (required, branch name or commit ref)",
  "baseline": "string (optional, default='main')",
  "depth": "integer (optional, default=5, min=1, max=10)",
  "page_size": "integer (optional, default=100, min=10, max=500)",
  "page": "integer (optional, default=1, min=1)"
}
```

**Output Contract**: `ImpactAnalysis` JSON object (see Section 2.8 for full schema)

### 2.2 Git Diff Algorithm

**Algorithm: `compute_aggregated_diff(branch, baseline)`**

```
Input: branch ref (e.g., "feature/checkout-refactor"), baseline ref (e.g., "main")
Output: List of changed files with their diff hunks

Algorithm:
  1. Fetch both refs: baseline_commit = resolve_ref(baseline), branch_commit = resolve_ref(branch)
  2. Compute merge-base: base_commit = merge_base(baseline_commit, branch_commit)
  3. Git diff: diff_output = git_diff_tree(base_commit, branch_commit, --name-status)
  4. For each changed file (A=add, M=modify, D=delete):
       - Run: git_diff_patch(base_commit, branch_commit, file_path)
       - Capture hunk offsets and line deltas
       - Store: ChangeRecord(file, change_type, hunk_lines)
  5. Return: aggregated list of ChangeRecord sorted by file_path

Complexity: O(commits_in_branch × files_changed) ≈ O(47 commits × 8 files) = O(376) for example PR

Error Handling:
  - If baseline not found: raise error code 404 with message "baseline ref not found"
  - If branch not found: raise error code 404 with message "branch ref not found"
  - If git command fails (disk I/O, permissions): raise error code 500 with message "git backend unavailable"
  - If repository is corrupt (bad refs): raise error code 422 with message "repository state invalid"

Example Output:
  ChangeRecord(file="payment/checkout.py", change_type="M", hunks=[
    Hunk(old_range="123-142", new_range="123-158", added_lines=16, removed_lines=1)
  ])
```

**Implementation Notes**:
- Use libgit2 (GitPython or native bindings) for performance
- Cache git results for 24 hours; invalidate on new commits to branch
- For repos >10GB, stream diff output to avoid OOM
- Diff must be **deterministic** (same branch/baseline always produces same diff)

---

### 2.3 AST Diffing & Symbol Detection

**Algorithm: `extract_changed_symbols(changed_files)`**

```
Input: List of ChangeRecord from git diff
Output: List of SymbolChange objects (function/class/method level granularity)

Algorithm:
  For each changed_file in changed_files:
    1. Determine language from file extension (.py → Python, .js → JavaScript, etc.)
    2. Parse old version (from baseline) with language-specific parser (tree-sitter)
    3. Parse new version (from branch) with language-specific parser
    4. Extract all symbols (functions, classes, methods, top-level vars):
         old_symbols = extract_ast_nodes(old_tree)
         new_symbols = extract_ast_nodes(new_tree)
    5. Diff symbol lists:
         For each symbol in old_symbols:
           If symbol NOT in new_symbols → SymbolChange(name, type="deleted")
           Else if signature(old) ≠ signature(new) → SymbolChange(name, type="modified", old_sig, new_sig)
         For each symbol in new_symbols:
           If symbol NOT in old_symbols → SymbolChange(name, type="added")
    6. For each modified symbol, extract signature detail:
         old_sig = signature_string(symbol, old_ast)
         new_sig = signature_string(symbol, new_ast)
         Store as: old_signature, new_signature for later Phase 2 analysis
  7. Return: aggregated SymbolChange list, grouped by file

Complexity: O(files × symbols_per_file) ≈ O(8 files × 50 symbols) = O(400)

Language-Specific Rules:

  PYTHON:
    - Use tree-sitter-python parser
    - Symbols: function_definition, class_definition, assignment (top-level only)
    - Signature: def func_name(param1: Type1, param2: Type2) -> ReturnType
    - Extract from @dataclass, @property decorators for context
    - Handle: async def, __init__, __repr__, dunder methods
    
  JAVASCRIPT / TYPESCRIPT:
    - Use tree-sitter-javascript (supports JSDoc + TypeScript)
    - Symbols: function_declaration, class_declaration, arrow_function (top-level), export_statement
    - Signature: function name(param1: Type1, param2: Type2): ReturnType { ... }
    - Extract from JSDoc: @param, @returns, @throws
    - Handle: default exports, named exports, re-exports, async/await
    
  JAVA:
    - Use tree-sitter-java parser
    - Symbols: class_declaration, method_declaration, interface_declaration, field_declaration
    - Signature: public ReturnType methodName(Type1 param1, Type2 param2) throws Exception1
    - Extract access modifiers (public, private, protected), checked exceptions
    
  GENERIC (fallback for unsupported languages):
    - Line-level diffing (treat each changed line as atomic unit)
    - Extract top-level functions by regex: def\s+\w+|function\s+\w+|class\s+\w+
    - This is less precise but enables language-agnostic basic support

Error Handling:
  - If parser crashes (malformed syntax): log warning, skip file, continue with other files
  - If file is binary: skip (no symbols to extract)
  - If old version not available (file is new): old_symbols = []
  - If new version not available (file is deleted): new_symbols = []
  - Return empty SymbolChange list if no symbols detected

Example Output:
  SymbolChange(
    name="checkout_process",
    type="modified",
    language="python",
    file="payment/checkout.py",
    old_signature="checkout_process(user_id: int, amount: float) -> OrderId",
    new_signature="checkout_process(user_id: int, amount: float, currency: str) -> OrderId"
  )
```

**Signature Format (Canonical)**:

For consistency across languages, store signatures in this format:
```
{language}:{symbol_name}({params}) -> {return_type}
```

Examples:
- `python:checkout_process(user_id: int, amount: float) -> OrderId`
- `javascript:createOrder(userId: number, amount: number, currency?: string): Promise<Order>`
- `java:public OrderId checkout(int userId, double amount, String currency)`

---

### 2.4 BFS Transitive Impact Propagation

**Algorithm: `bfs_transitive_closure(changed_symbols, dependency_graph, depth_limit)`**

```
Input:
  - changed_symbols: List of SymbolChange objects from Phase 1.3
  - dependency_graph: Existing CodeOracle graph (vertices=functions, edges=calls)
  - depth_limit: max hops to traverse (default=5)
  
Output: List of ImpactNode objects (source→target relationships with distance & confidence)

Algorithm:
  result = []
  queue = Queue()
  visited = Set()  // Track visited nodes to avoid duplicate processing
  
  // Initialize: for each changed symbol, start BFS
  for each symbol in changed_symbols:
    node_id = lookup_graph_node(symbol.name, symbol.file)
    if node_id exists:
      queue.enqueue((node_id, distance=0))
      visited.add(node_id)
    else:
      log_warning("Symbol not in dependency graph: " + symbol.name)
  
  // BFS traversal
  while queue is not empty:
    current_node, current_distance = queue.dequeue()
    
    if current_distance >= depth_limit:
      continue  // Don't traverse beyond depth limit
    
    // Find all direct callers (inbound edges)
    callers = dependency_graph.inbound_edges(current_node)
    
    for each (caller_node, call_metadata) in callers:
      if caller_node in visited and distance_to_caller <= current_distance + 1:
        continue  // Already visited at equal or shorter distance
      
      visited.add(caller_node)
      next_distance = current_distance + 1
      
      // Compute confidence score
      base_confidence = 1.0
      distance_decay = 0.85 ^ next_distance  // e.g., 0.85^1=0.85, 0.85^2=0.7225
      confidence = base_confidence * distance_decay
      
      // Extract call frequency from metadata (e.g., "high", "medium", "low")
      call_frequency = call_metadata.get("frequency", "low")
      
      result.append(ImpactNode(
        source_symbol=current_node.name,
        target_symbol=caller_node.name,
        distance=next_distance,
        confidence=confidence,
        call_frequency=call_frequency,
        call_count=call_metadata.get("count", 1)
      ))
      
      // Enqueue next level
      queue.enqueue((caller_node, next_distance))
  
  return result

Complexity: O(V + E) where V=nodes, E=edges in impact graph
  Example: BFS on 5 changed functions, depth=5
    Typical: ~1000 visited nodes, ~2000 edges → O(3000) traversal

Edge Cases:
  1. Cycles in dependency graph (A calls B, B calls A):
     - Handled by visited set; each node processed once
     - Distance reflects shortest path (BFS property)
  
  2. Self-loops (function calls itself recursively):
     - Treated as distance=0 cycle (ignored after first visit)
     - Not included in impact recommendations
  
  3. Orphaned nodes (no outbound edges):
     - If a changed function has no callers, result for that function is empty
     - This is correct (no transitively impacted functions)
  
  4. Large impact graphs (>10,000 nodes at depth ≤ 5):
     - Handled by pagination (see Section 2.5)
     - BFS completes; results paginated at output time

Error Handling:
  - If dependency_graph is missing or corrupt: raise error code 500 "graph backend unavailable"
  - If node_id lookup fails: log warning, skip that changed_symbol
  - If depth_limit < 1: raise error code 400 "depth_limit must be >= 1"
  - If depth_limit > 10: reject with error code 400 "depth_limit exceeds maximum"

Example Trace:
  Input:
    changed_symbols = [checkout_process]
    dependency_graph contains edges:
      order_service.create_order → checkout_process
      subscription_service.renew → order_service.create_order
      webhook_handler.handle_stripe_event → subscription_service.renew
  
  Execution:
    Iteration 0: Process checkout_process (distance=0)
      Queue: [(create_order, distance=1)]
      Visited: {checkout_process}
    
    Iteration 1: Process create_order (distance=1)
      confidence_1 = 1.0 * 0.85^1 = 0.85
      Queue: [(renew, distance=2)]
      Visited: {checkout_process, create_order}
      Result: ImpactNode(create_order → checkout_process, distance=1, confidence=0.85)
    
    Iteration 2: Process renew (distance=2)
      confidence_2 = 1.0 * 0.85^2 = 0.7225
      Queue: [(handle_stripe_event, distance=3)]
      Result: ImpactNode(renew → create_order, distance=2, confidence=0.7225)
    
    Iteration 3: Process handle_stripe_event (distance=3)
      confidence_3 = 1.0 * 0.85^3 = 0.614125
      Queue: []
      Result: ImpactNode(handle_stripe_event → renew, distance=3, confidence=0.614125)
  
  Final Output:
    [
      ImpactNode(create_order, distance=1, confidence=0.85, call_freq="high", call_count=3),
      ImpactNode(renew, distance=2, confidence=0.72, call_freq="medium", call_count=1),
      ImpactNode(handle_stripe_event, distance=3, confidence=0.61, call_freq="low", call_count=1)
    ]
```

**Confidence Decay Details**:

The formula `confidence = 1.0 * (0.85 ^ distance)` is calibrated as follows:
- Distance 0 (direct change): confidence = 1.0 (100% certain to need testing)
- Distance 1 (direct caller): confidence = 0.85 (85% likely to be affected)
- Distance 2: confidence = 0.7225 (72.25%)
- Distance 3: confidence = 0.614125 (61.4%)
- Distance 4: confidence = 0.522 (52.2%)
- Distance 5: confidence = 0.444 (44.4%)

**Rationale**: Each hop adds uncertainty (function might not always call the changed function under all code paths, or call might be conditional). The 0.85 multiplier reflects the empirical observation that ~15% of callers are unaffected by upstream changes (due to branching, exception handling, fallbacks).

---

### 2.5 Pagination Algorithm

**Problem**: For large codebases, a single changed function might impact 10,000+ functions transitively. Returning all in one response violates JSON size constraints and UX expectations (QA needs top N, not all).

**Algorithm: `paginate_impact_results(all_impact_nodes, page_size, page_num)`**

```
Input:
  - all_impact_nodes: Complete list of ImpactNode from BFS
  - page_size: items per page (10-500, default 100)
  - page_num: page number (1-indexed)

Output: Paginated response with metadata

Algorithm:
  total_count = len(all_impact_nodes)
  
  // Sort by confidence descending (highest confidence first)
  sorted_nodes = sort_by(all_impact_nodes, confidence, descending=true)
  
  // Calculate pagination
  total_pages = ceil(total_count / page_size)
  if page_num > total_pages and total_pages > 0:
    return error 404 "page out of range"
  
  start_idx = (page_num - 1) * page_size
  end_idx = min(start_idx + page_size, total_count)
  
  page_results = sorted_nodes[start_idx:end_idx]
  
  return {
    "total": total_count,
    "returned": len(page_results),
    "page": page_num,
    "page_size": page_size,
    "total_pages": total_pages,
    "has_next": page_num < total_pages,
    "has_prev": page_num > 1,
    "next_page": page_num + 1 if has_next else null,
    "prev_page": page_num - 1 if has_prev else null,
    "results": page_results
  }

Complexity: O(n log n) for sorting (one-time), O(page_size) for slicing

Cursor-Based Alternative (Future Enhancement):
  // For very large result sets (>100k items), use opaque cursor instead of page numbers
  // Cursor = base64(offset + sort_params)
  cursor = base64_encode({"offset": start_idx, "sort": "confidence_desc"})
  return { "results": [...], "next_cursor": cursor_for_next_page }
  
  // This avoids O(n) offset scanning on repeated pagination
  // Implement in Phase 2+ if performance issues arise

Error Handling:
  - If page_size < 10: return error 400 "page_size too small"
  - If page_size > 500: return error 400 "page_size exceeds maximum"
  - If page_num < 1: return error 400 "page_num must be >= 1"
  - If total_count = 0: return valid empty response (no error)

Example:
  Input: all_impact_nodes has 250 nodes, page_size=100, page_num=2
  Output:
    {
      "total": 250,
      "returned": 100,
      "page": 2,
      "page_size": 100,
      "total_pages": 3,
      "has_next": true,
      "has_prev": true,
      "next_page": 3,
      "prev_page": 1,
      "results": [node_100 ... node_199]
    }
```

---

### 2.6 Phase 1 API Endpoint

**HTTP Contract**:
```
POST /api/v1/projects/{project_id}/impact-analysis

Request:
  Content-Type: application/json
  {
    "branch": "feature/checkout-refactor",
    "baseline": "main",
    "depth": 5,
    "page_size": 100,
    "page": 1
  }

Response (200 OK):
  Content-Type: application/json
  {
    "id": "analysis_20260901_abc123",
    "project_id": "payment-service",
    "branch": "feature/checkout-refactor",
    "baseline": "main",
    "computed_at": "2026-09-01T10:15:30.000Z",
    "status": "completed",  // or "processing", "failed"
    "analysis": {
      "changed_files": 8,
      "changed_symbols": 5,
      "changed_external_calls": 2,
      "total_impacted_within_depth": 43,
      "depth_breakdown": {
        "distance_0": 5,   // Direct changes
        "distance_1": 12,
        "distance_2": 18,
        "distance_3": 5,
        "distance_4": 3,
        "distance_5": 0
      }
    },
    "changed_symbols": [
      {
        "id": "sym_checkout_process",
        "name": "checkout_process",
        "type": "function",
        "language": "python",
        "file": "payment/checkout.py",
        "change_type": "modified",
        "old_signature": "checkout_process(user_id: int, amount: float) -> OrderId",
        "new_signature": "checkout_process(user_id: int, amount: float, currency: str) -> OrderId",
        "impact": {
          "total_impacted": 23,
          "returned": 3,
          "results": [
            {
              "name": "create_order",
              "file": "order/service.py",
              "distance": 1,
              "confidence": 0.85,
              "call_frequency": "high",
              "call_count": 3
            },
            {
              "name": "process_subscription",
              "file": "subscription/service.py",
              "distance": 2,
              "confidence": 0.7225,
              "call_frequency": "medium",
              "call_count": 1
            },
            {
              "name": "handle_stripe_event",
              "file": "webhooks/stripe.py",
              "distance": 3,
              "confidence": 0.614,
              "call_frequency": "low",
              "call_count": 1
            }
          ],
          "pagination": {
            "page": 1,
            "page_size": 3,
            "total": 23,
            "has_next": true,
            "next_page": 2
          }
        }
      }
    ],
    "pagination": {
      "page": 1,
      "page_size": 100,
      "total_changed": 5,
      "has_next": false
    }
  }

Response (400 Bad Request):
  {
    "error": "invalid_depth",
    "message": "depth must be between 1 and 10",
    "status": 400
  }

Response (404 Not Found):
  {
    "error": "branch_not_found",
    "message": "branch 'feature/checkout-refactor' does not exist in repo",
    "status": 404
  }

Response (500 Internal Server Error):
  {
    "error": "git_backend_unavailable",
    "message": "failed to compute git diff; check repository state",
    "status": 500,
    "request_id": "req_xyz"
  }
```

**Performance Requirements**:
- Response time P95 < 2 seconds for repos with ≤5,000 functions
- Response time P95 < 5 seconds for repos with 5,000-20,000 functions
- If slower, async job should be offered (202 Accepted with polling endpoint)

---

### 2.7 Data Model (Phase 1)

**SQL DDL**:
```sql
CREATE TABLE branch_impact_analyses (
  id BIGSERIAL PRIMARY KEY,
  project_id UUID NOT NULL REFERENCES projects(id),
  branch VARCHAR(255) NOT NULL,
  baseline VARCHAR(255) NOT NULL DEFAULT 'main',
  computed_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
  status VARCHAR(50) NOT NULL DEFAULT 'pending', -- pending, processing, completed, failed
  is_bug_fix BOOLEAN DEFAULT NULL,  -- NULL=unknown, true=bug fix, false=feature
  is_bug_fix_manual BOOLEAN DEFAULT false,  -- If QA manually marked as bug-fix
  error_message TEXT,
  created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
  
  UNIQUE(project_id, branch, baseline),
  INDEX(project_id, computed_at),
  INDEX(status)
);

CREATE TABLE symbol_changes (
  id BIGSERIAL PRIMARY KEY,
  analysis_id BIGINT NOT NULL REFERENCES branch_impact_analyses(id) ON DELETE CASCADE,
  project_id UUID NOT NULL,
  branch VARCHAR(255) NOT NULL,
  symbol_name VARCHAR(512) NOT NULL,
  symbol_type VARCHAR(50) NOT NULL, -- function, class, method, field, interface
  language VARCHAR(50) NOT NULL,  -- python, javascript, java, etc.
  file_path VARCHAR(512) NOT NULL,
  change_type VARCHAR(20) NOT NULL,  -- added, modified, deleted
  old_signature TEXT,  -- NULL if change_type='added'
  new_signature TEXT,  -- NULL if change_type='deleted'
  created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
  
  UNIQUE(analysis_id, symbol_name, file_path),
  INDEX(project_id, branch),
  INDEX(analysis_id),
  FULLTEXT INDEX (symbol_name)  -- For search
);

CREATE TABLE impact_nodes (
  id BIGSERIAL PRIMARY KEY,
  analysis_id BIGINT NOT NULL REFERENCES branch_impact_analyses(id) ON DELETE CASCADE,
  project_id UUID NOT NULL,
  source_symbol_id BIGINT NOT NULL REFERENCES symbol_changes(id),
  source_symbol_name VARCHAR(512) NOT NULL,
  target_symbol_name VARCHAR(512) NOT NULL,
  target_file_path VARCHAR(512),
  distance INT NOT NULL,  -- Hops from changed symbol
  confidence DECIMAL(5,4) NOT NULL,  -- 0.0000 to 1.0000
  call_frequency VARCHAR(50) NOT NULL,  -- low, medium, high
  call_count INT NOT NULL DEFAULT 1,
  created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
  
  INDEX(analysis_id, distance),
  INDEX(project_id, distance),
  INDEX(confidence DESC),
  UNIQUE(analysis_id, source_symbol_name, target_symbol_name)
);

-- Indices for querying
CREATE INDEX idx_analyses_by_project ON branch_impact_analyses(project_id, created_at DESC);
CREATE INDEX idx_impact_by_confidence ON impact_nodes(project_id, confidence DESC);
```

**Data Retention Policy**:
- Keep `branch_impact_analyses` and related records for **180 days** after last access
- Auto-delete old analyses (via cleanup job, runs nightly)
- Manual purge endpoint: `DELETE /api/v1/projects/{id}/analyses/{analysis_id}`

---

### 2.8 Phase 1 Success Criteria

**Testable Success Criteria** (all must pass):

1. **Correctness**: For 20 random branches, manually verify that Phase 1 detected all changed functions
   - Success: ≥18/20 branches have 100% symbol detection (no missed functions)
   - Measurement: Manual review + AST validation

2. **Confidence Accuracy**: QA scores Phase 1 impact recommendations
   - Success: ≥85% of "high confidence" (≥0.85) impacted functions are confirmed necessary to test
   - Measurement: Post-test survey

3. **Performance**: Response time for typical PR (8 files, 5 symbols, 50 impacted)
   - Success: P95 latency < 2 seconds
   - Measurement: Load test with 100 concurrent requests

4. **Pagination Correctness**: Verify paginated results are identical to unpaginated, just split
   - Success: For N results, `[page1 ∪ page2 ∪ ... ∪ pageN] = [all_results]` and no duplicates
   - Measurement: Unit test comparing serialized result sets

5. **Edge Case Handling**: 
   - Success: Orphaned symbols (no callers) handled gracefully (empty impact list)
   - Success: Cycles detected and handled (no infinite loops)
   - Success: Self-loops ignored (confidence not artificially boosted)
   - Measurement: Unit tests + code review

6. **Error Handling**:
   - Success: Git command failure returns 500, not 200 with corrupted data
   - Success: Missing branch returns 404, not 500
   - Success: Invalid depth returns 400 with clear error message
   - Measurement: Integration tests covering error paths

7. **Data Consistency**:
   - Success: Running Phase 1 twice on same branch returns byte-identical results (deterministic)
   - Measurement: E2E test with repeated runs

8. **Caching**:
   - Success: Second request for same (project, branch, baseline) returns from cache within 50ms
   - Measurement: Cache hit rate monitoring

---

## 3. Phase 2 Specification: Contract & Deprecation Detection

### 3.1 Overview

Phase 2 enriches Phase 1 output by classifying the **kind** of change each symbol underwent (breaking vs. compatible). It also detects deprecation markers and external API mutations.

**Input**: `ImpactAnalysis` from Phase 1 (specifically: `changed_symbols` list with old/new signatures)

**Output**: Enhanced `ImpactAnalysis` with `contract_analysis` fields added to each symbol

### 3.2 Breaking Change Classification

**Definition**: A change is **breaking** if code calling the changed function **must** be updated.

**Rules** (evaluated in order; first match wins):

```
Rule 1: Required Parameter Added
  Condition: 
    - new_signature has parameter P that old_signature lacks
    - P has no default value (required)
  Classification: BREAKING
  Reason: "Required parameter '{param}' added; all callers must provide it"
  Example:
    old: checkout_process(user_id: int, amount: float)
    new: checkout_process(user_id: int, amount: float, currency: str)
    Breaking? YES (currency has no default)
    
    old: checkout_process(user_id: int, amount: float)
    new: checkout_process(user_id: int, amount: float, currency: str = "USD")
    Breaking? NO (currency has default)

Rule 2: Parameter Type Changed
  Condition:
    - Parameter P exists in both signatures
    - Type of P changed (e.g., int → str, float → Decimal)
  Classification: BREAKING
  Reason: "Parameter '{param}' type changed from {old_type} to {new_type}"
  Example:
    old: process_payment(amount: float)
    new: process_payment(amount: str)  // Now expects JSON string
    Breaking? YES
    
  Caveat: Type widening is sometimes compatible (int → float is usually safe in practice,
          but technically breaking for type-strict systems). Flag as breaking to be conservative.

Rule 3: Return Type Changed
  Condition:
    - Function return type changed
    - New type is not a supertype/subtype of old type
  Classification: BREAKING
  Reason: "Return type changed from {old_type} to {new_type}"
  Example:
    old: get_order() -> Order
    new: get_order() -> Order | None  // Caller must now handle None
    Breaking? YES (callers expecting Order object may crash if None)

Rule 4: Exception Signature Changed
  Condition:
    - Function now throws new checked exceptions (languages like Java)
    - Caller code must handle them
  Classification: BREAKING
  Reason: "Exception signature changed: added {exception1}, {exception2}"
  Example:
    old: checkout() throws PaymentException
    new: checkout() throws PaymentException, NetworkException, DatabaseException
    Breaking? YES

Rule 5: Method Removed
  Condition: Method existed, now deleted
  Classification: BREAKING
  Reason: "Method removed entirely"

Rule 6: All Other Changes
  Classification: COMPATIBLE
  Reason: "Implementation changed, public interface unchanged"
  Example:
    old: def calculate_total(items): return sum(i.price for i in items)
    new: def calculate_total(items): 
           return sum(i.price * i.quantity for i in items)
    Breaking? NO (signature same, behavior changed, but compatible for callers)

Algorithm:
  function classify_breaking_change(old_sig, new_sig):
    if new_sig is DELETED:
      return BREAKING, "Function removed"
    
    if new_sig is ADDED:
      return COMPATIBLE, "New function, no breaking change"
    
    parse old_params = extract_parameters(old_sig)
    parse new_params = extract_parameters(new_sig)
    
    // Check Rule 1: Required parameters added
    for param in new_params:
      if param NOT in old_params:
        if param.default_value is None:  // Required parameter
          return BREAKING, "Required parameter '{param}' added"
    
    // Check Rule 2: Parameter types changed
    for param in new_params:
      if param in old_params:
        if old_params[param].type ≠ new_params[param].type:
          return BREAKING, "Parameter type changed: {param}"
    
    // Check Rule 3: Return type changed
    old_return = extract_return_type(old_sig)
    new_return = extract_return_type(new_sig)
    if old_return ≠ new_return:
      if not is_subtype(old_return, new_return):  // Old callers expect old_return
        return BREAKING, "Return type changed from {old} to {new}"
    
    // Check Rule 4: Exceptions changed (Java, C#, etc.)
    old_exceptions = extract_exceptions(old_sig)
    new_exceptions = extract_exceptions(new_sig)
    if new_exceptions - old_exceptions is not empty:
      return BREAKING, "Exceptions added: {new_exceptions - old_exceptions}"
    
    return COMPATIBLE, "Implementation changed, interface same"

Complexity: O(parameters) ≈ O(10 params) per symbol
```

### 3.3 Deprecation Detection

**Algorithm: `detect_deprecation(symbol_node, old_ast, new_ast)`**

```
Input:
  - symbol_node: AST node for function/class
  - old_ast: Parse tree from baseline
  - new_ast: Parse tree from branch

Output:
  - is_deprecated: boolean
  - deprecation_message: string (if deprecated)
  - replacement: string (suggested alternative, if known)

Algorithm:
  deprecation_markers = [
    "@deprecated",
    "# deprecated",
    "@Deprecated",
    "[[deprecated]]",
    "TODO: remove in v",
    "FIXME: deprecated",
    "wontfix: deprecated"
  ]
  
  comments = extract_comments_and_docstrings(symbol_node)
  
  for each marker in deprecation_markers:
    if marker.lower() in comments.lower():
      deprecation_message = extract_paragraph_containing(marker, comments)
      
      // Try to extract replacement
      replacement = null
      if "use " in deprecation_message.lower():
        replacement = extract_suggested_alternative(deprecation_message)
      
      return {
        is_deprecated: true,
        message: deprecation_message,
        replacement: replacement
      }
  
  return {
    is_deprecated: false,
    message: null,
    replacement: null
  }

Language-Specific Patterns:

  PYTHON:
    """
    .. deprecated:: 1.2.0
       Use :func:`new_function` instead.
    """
    Also: # TODO: remove this in v2.0
  
  JAVASCRIPT / TYPESCRIPT:
    /**
     * @deprecated Use newFunction() instead. Will be removed in v2.0.
     */
    Also: // TODO: deprecated - migrate to new API
  
  JAVA:
    @Deprecated(since="1.2", forRemoval=true)
    public void oldMethod() { }
  
  C# / DOTNET:
    [Obsolete("Use NewMethod instead.")]
    public void OldMethod() { }

Complexity: O(comment_size) ≈ O(100 lines of comments) per symbol

Error Handling:
  - If AST parsing fails: skip deprecation check, return is_deprecated=null
  - If comments are very large (>10,000 chars): truncate, warn log
```

### 3.4 External API Change Detection

**Algorithm: `detect_external_api_changes(changed_symbols, dependency_graph)`**

```
Input:
  - changed_symbols: List of SymbolChange from Phase 1
  - dependency_graph: CodeOracle graph with external call nodes marked

Output:
  - external_calls_changed: List of {external_service, old_call, new_call, change_type}

Algorithm:
  result = []
  
  for each symbol in changed_symbols:
    if symbol.change_type is "deleted":
      continue  // Deleted functions don't call anything new
    
    // Find all outbound edges from this symbol to external nodes
    outbound_calls = dependency_graph.outbound_edges(symbol, filter=external_only)
    
    for each call in outbound_calls:
      external_service = identify_external_service(call.target)
      
      if external_service is null:
        continue  // Internal call, not external
      
      // Extract call signature from AST
      old_call_sig = extract_call_from_ast(symbol.old_ast_node, call.target)
      new_call_sig = extract_call_from_ast(symbol.new_ast_node, call.target)
      
      if old_call_sig ≠ new_call_sig:
        change = classify_external_change(old_call_sig, new_call_sig)
        result.append({
          external_service: external_service,
          old_call: old_call_sig,
          new_call: new_call_sig,
          change_type: change,
          affected_by: [symbol.name],
          severity: classify_severity(change)  // low, medium, high
        })
  
  return result

External Service Identification:
  Look for patterns:
    - import stripe / from stripe import charge → external_service = "stripe"
    - require('redis') → external_service = "redis"
    - HTTP calls: requests.get("https://api.example.com") → external_service = "example.com"
    - Database: db.execute() → external_service = "database"

Example:
  old_call: stripe.charge(amount=100, card_id='xxx')
  new_call: stripe.charge(amount=100, card_id='xxx', currency='USD')
  change_type: "new_optional_param"
  severity: "low" (backward compatible)
  
  old_call: stripe.charge(amount=100, card_id='xxx')
  new_call: stripe.charge(amount=100, payment_method_id='xxx')  # card_id renamed
  change_type: "param_renamed"
  severity: "high" (will fail if card_id still sent)
```

### 3.5 Phase 2 Output Contract

Phase 2 adds these fields to the Phase 1 `ImpactAnalysis` response:

```json
{
  "changed_symbols": [
    {
      "name": "checkout_process",
      "change_type": "modified",
      ...  // Phase 1 fields preserved
      "contract_analysis": {
        "classification": "breaking",  // or "compatible", "deprecation"
        "classification_reason": "Required parameter 'currency' added; all callers must provide it",
        "breaking_details": {
          "reason": "new_required_param",
          "param_name": "currency",
          "param_type": "str"
        },
        "signature_changed": true,
        "params_added": ["currency"],
        "params_removed": [],
        "params_type_changed": [],
        "return_type_changed": false,
        "exceptions_added": [],
        "exceptions_removed": []
      },
      "deprecation_info": {
        "is_deprecated": false,
        "message": null,
        "replacement": null,
        "deprecated_since": null,
        "removal_version": null
      },
      "external_calls_changed": [
        {
          "external_service": "stripe-api",
          "old_call": "stripe.charge(amount=100, card_id='xxx')",
          "new_call": "stripe.charge(amount=100, card_id='xxx', currency='USD')",
          "change_type": "new_optional_param",
          "severity": "low"
        }
      ]
    }
  ]
}
```

---

### 3.6 Phase 2 Success Criteria

1. **Accuracy**: Test on 50 known breaking/compatible changes
   - Success: ≥95% correct classification (precision ≥95%, recall ≥90%)
   - Measurement: Unit tests + manual validation

2. **Deprecation Detection**: 100% of marked deprecations detected
   - Success: Scan 20 files with deprecation markers; find all
   - Measurement: Unit tests with diverse marker formats

3. **External API Detection**:
   - Success: 100% of external calls to Stripe, AWS, Redis detected
   - Measurement: Integration tests with real dependency graph

4. **Performance**: Contract analysis adds <200ms to Phase 1 time
   - Success: Phase 1+2 combined < 2.2 seconds P95
   - Measurement: Load test

---

## 4. Phase 3 Specification: QA Test Recommendations

### 4.1 Overview

Phase 3 takes Phase 1 (impact) + Phase 2 (contracts) and generates **ranked, actionable test recommendations** for QA. It incorporates:
- Confidence scoring (distance + historical defect weighting)
- Test type classification (direct, transitive, regression, external)
- Bug-fix detection (auto + manual)
- Markdown export for QA tools

**Input**: 
- Phase 1 `ImpactAnalysis` (changed symbols + impact graph)
- Phase 2 contract analysis (breaking/compatible/deprecated)
- Historical defect database (function → bug count)
- PR metadata (commit message, PR title)

**Output**:
- `TestRecommendations` JSON object (see Section 4.8)
- Markdown export (QA-friendly format)

### 4.2 Confidence Scoring Formula

**Final Confidence Calculation**:

```
confidence_final = base_confidence 
                 × distance_penalty
                 × defect_boost
                 × contract_multiplier
                 (capped at 1.0)

Where:

  base_confidence = 1.0 for all functions (uniform start)
  
  distance_penalty = 0.85 ^ distance  // From Phase 1
    distance 0: 1.0
    distance 1: 0.85
    distance 2: 0.7225
    distance 3: 0.614
    distance 4: 0.522
    distance 5: 0.444
  
  defect_boost = 1.0 + (0.2 × min(historical_bug_count, 5))
    no bugs: 1.0
    1 bug: 1.2
    2 bugs: 1.4
    3 bugs: 1.6
    4 bugs: 1.8
    5+ bugs: 2.0
    
  contract_multiplier = 1.2 if change_is_breaking else 1.0
    Breaking change increases confidence (must test)
    Compatible change: no boost
  
  Examples:
  
    Scenario A: Direct change, breaking, no bug history
      confidence = 1.0 × 1.0 × 1.0 × 1.2 = 1.2 → capped at 1.0
    
    Scenario B: Distance 2, compatible, 2 prior bugs
      confidence = 1.0 × 0.7225 × 1.4 × 1.0 = 1.0115 → capped at 1.0
    
    Scenario C: Distance 3, compatible, 1 prior bug
      confidence = 1.0 × 0.614 × 1.2 × 1.0 = 0.7368
    
    Scenario D: Distance 1, breaking, 3 prior bugs
      confidence = 1.0 × 0.85 × 1.6 × 1.2 = 1.632 → capped at 1.0
```

**Capping Rationale**: Confidence ≤ 1.0 represents "definitely test this", so we cap at 1.0. Values >1.0 indicate "extra caution" but don't increase the priority tier.

### 4.3 Bug-Fix Auto-Detection

**Algorithm: `detect_bug_fix_branch(branch_name, commit_messages, pr_title, pr_description)`**

```
Input:
  - branch_name: e.g., "feature/checkout-refactor"
  - commit_messages: array of commit message strings
  - pr_title: GitHub PR title
  - pr_description: GitHub PR description

Output:
  - is_bug_fix: boolean
  - detection_method: "auto_commit" | "auto_branch" | "auto_pr" | "manual" | "none"
  - keywords_matched: array of keyword matches
  - confidence: 0.0-1.0

Algorithm:
  bug_fix_keywords = [
    "bug", "fix", "hotfix", "patch", "bugfix", "repair", "issue",
    "crash", "error", "broken", "regression", "critical", "urgent",
    "security", "vulnerability", "cve"
  ]
  
  keywords_found = []
  
  // Check commit messages
  for each message in commit_messages:
    for each keyword in bug_fix_keywords:
      if keyword.lower() in message.lower():
        keywords_found.append((keyword, source="commit_message"))
  
  // Check branch name
  for each keyword in bug_fix_keywords:
    if keyword in branch_name.lower():
      keywords_found.append((keyword, source="branch_name"))
  
  // Check PR title
  for each keyword in bug_fix_keywords:
    if keyword in pr_title.lower():
      keywords_found.append((keyword, source="pr_title"))
  
  // Check PR description (first 500 chars)
  for each keyword in bug_fix_keywords:
    if keyword in pr_description.lower()[:500]:
      keywords_found.append((keyword, source="pr_description"))
  
  if len(keywords_found) > 0:
    return {
      is_bug_fix: true,
      detection_method: "auto_" + keywords_found[0].source,
      keywords_matched: keywords_found,
      confidence: min(len(keywords_found) / 5, 1.0)  // Higher confidence with more hits
    }
  
  return {
    is_bug_fix: false,
    detection_method: "none",
    keywords_matched: [],
    confidence: 0.0
  }

Caveat: This is a heuristic. False positives expected (~10% of feature branches incorrectly flagged).
        QA can override with manual checkbox (Phase 5 UI).
```

### 4.4 Historical Defect Weighting

**Data Model**:
```sql
CREATE TABLE defect_history (
  id BIGSERIAL PRIMARY KEY,
  project_id UUID NOT NULL,
  function_name VARCHAR(512) NOT NULL,
  file_path VARCHAR(512),
  bug_count INT DEFAULT 0,
  last_bug_date DATE,
  bug_dates JSON,  -- Array of dates: ["2024-01-15", "2024-03-22", ...]
  created_at TIMESTAMP DEFAULT NOW(),
  
  UNIQUE(project_id, function_name),
  INDEX(project_id, bug_count DESC)
);
```

**Update Mechanism**:
- When QA manually marks a branch as bug-fix (or auto-detection triggers), system updates `defect_history`
- For each symbol in `changed_symbols` of the branch:
  - Increment `bug_count`
  - Append current date to `bug_dates`
  - Update `last_bug_date`

**Weighting Formula** (in Phase 3 scoring):
```
defect_boost = 1.0 + (0.2 × min(bug_count_for_function, 5))

Examples:
  0 bugs: boost = 1.0
  1 bug: boost = 1.2
  2 bugs: boost = 1.4
  3 bugs: boost = 1.6
  4 bugs: boost = 1.8
  5+ bugs: boost = 2.0
```

**Cold Start Problem**: 
- New functions have bug_count=0 (no historical data)
- This is fine; confidence remains based on distance + breaking status
- System learns as PR history accumulates (expect 1-2 months data before meaningful signal)

### 4.5 Test Type Classification

**Algorithm: `classify_test_type(symbol, changed_symbols, impact_distance, is_breaking)`**

```
Classification Rules:

  1. DIRECT
     Condition: symbol is in changed_symbols
     Confidence: 1.0
     Reason: "Function directly modified"
     Test Scenarios:
       - Test function with new signature
       - Test behavior changes (if any)
       - Test error paths if exceptions changed
  
  2. TRANSITIVE
     Condition: symbol is transitively impacted (distance > 0)
     Confidence: 0.85^distance (decays with hops)
     Reason: "Calls changed function at distance {distance}"
     Test Scenarios:
       - Test function with changed dependencies
       - Test integration with modified callees
       - Test edge cases if breaking change upstream
  
  3. REGRESSION
     Condition: 
       - Historical bug_count > 0 for this function AND
       - PR is marked as bug_fix (auto or manual)
     Confidence: 0.8-1.0 (depends on distance + bug history)
     Reason: "Historical: {bug_count} bugs found in this function ({dates})"
     Test Scenarios:
       - Run regression tests for this module (if test suite exists)
       - Test scenarios that triggered prior bugs
       - Verify bug fix didn't introduce new issues
  
  4. EXTERNAL
     Condition: symbol calls external API AND external API signature changed
     Confidence: 0.85 (external changes may be contained)
     Reason: "Changed function calls external service {service}; API changed"
     Test Scenarios:
       - Test external API integration (mocked or staging)
       - Test error handling for new external exceptions
       - Test timeout/retry logic for external calls

Examples:

  Symbol: checkout_process
  In changed_symbols? YES
  Test Type: DIRECT
  Confidence: 1.0 → 1.2 (with breaking boost) → capped at 1.0
  
  Symbol: create_order
  In changed_symbols? NO
  Distance to changed? 1 (calls checkout_process)
  Test Type: TRANSITIVE
  Confidence: 1.0 × 0.85 = 0.85
  
  Symbol: legacy_payment_processor
  In changed_symbols? NO
  Distance to changed? 4
  Bug history? 2 prior bugs
  Test Type: TRANSITIVE (+ REGRESSION boost)
  Confidence: 1.0 × (0.85^4) × 1.4 = 0.522 × 1.4 = 0.7308
```

### 4.6 Test Recommendation Ranking

**Sorting Priority** (descending):

1. **Confidence** (primary sort key)
   - Higher confidence first (1.0 before 0.9 before 0.7)
2. **Test Type** (secondary sort key)
   - DIRECT > REGRESSION > TRANSITIVE > EXTERNAL
3. **Estimated Effort** (tertiary sort key, for same confidence)
   - Lower effort first (10 min before 30 min before 60 min)

**Estimated Effort Calculation**:

```
estimated_effort_minutes = base_effort × complexity_multiplier

  base_effort:
    DIRECT test: 15 minutes (simple, just test the change)
    TRANSITIVE test: 20 minutes (must test integration)
    REGRESSION test: 30 minutes (must run regression suite)
    EXTERNAL test: 25 minutes (setup mocks/staging, run)
  
  complexity_multiplier:
    No history: 1.0
    1-2 symbols affected: 1.0
    3-5 symbols affected: 1.2
    6+ symbols affected: 1.5
  
  Examples:
    DIRECT, 2 affected: 15 × 1.0 = 15 min
    REGRESSION, 5 affected: 30 × 1.2 = 36 min
    TRANSITIVE, 10 affected: 20 × 1.5 = 30 min
  
  Total effort = sum of estimated_effort for all recommendations
  (Used in Phase 5 UI to show "Estimated testing time: 60 min")
```

### 4.7 Phase 3 API Endpoint

```
POST /api/v1/projects/{project_id}/test-recommendations

Request:
  {
    "branch": "feature/checkout-refactor",
    "baseline": "main",
    "confidence_threshold": 0.6,  // Only return recs with confidence >= threshold
    "include_regression": true,
    "limit": 50  // Max recommendations to return
  }

Response (200 OK):
  {
    "id": "testrec_20260901_xyz",
    "project_id": "payment-service",
    "branch": "feature/checkout-refactor",
    "branch_type": "feature",  // or "bug-fix"
    "is_bug_fix": false,
    "bug_fix_detection": {
      "auto_detected": false,
      "method": "none",
      "keywords_found": [],
      "manual_override": false
    },
    "analysis_id": "analysis_20260901_abc123",  // Reference to Phase 1
    "test_plan": [
      {
        "priority": 1,
        "test_type": "direct",
        "function": "checkout_process",
        "file": "payment/checkout.py",
        "language": "python",
        "confidence": 1.0,
        "reason": "Function directly modified with breaking change",
        "change_kind": "breaking",
        "breaking_reason": "Required parameter 'currency' added",
        "distance": 0,
        "call_frequency": "high",
        "test_scenarios": [
          "Test new 'currency' parameter (required)",
          "Test backward compat if legacy callers exist",
          "Test payment flow with currency conversion"
        ],
        "estimated_effort_minutes": 15,
        "associated_bugs": []
      },
      {
        "priority": 2,
        "test_type": "transitive",
        "function": "create_order",
        "file": "order/service.py",
        "language": "python",
        "confidence": 0.85,
        "reason": "Direct caller of checkout_process()",
        "change_kind": "breaking (cascading)",
        "distance": 1,
        "call_frequency": "high",
        "test_scenarios": [
          "Order creation with new checkout signature",
          "Currency propagation to checkout()",
          "Error handling if checkout() fails with new param"
        ],
        "estimated_effort_minutes": 20,
        "associated_bugs": []
      },
      {
        "priority": 3,
        "test_type": "external",
        "external_service": "stripe-api",
        "function": "checkout_process",
        "confidence": 0.88,
        "reason": "checkout_process() now passes 'currency' to stripe.charge()",
        "test_scenarios": [
          "Stripe charge with currency param succeeds",
          "Currency conversion works (if applicable)",
          "Webhook handling for new charge format"
        ],
        "estimated_effort_minutes": 25,
        "risk_level": "medium"
      }
    ],
    "summary": {
      "total_recommendations": 12,
      "by_type": {
        "direct": 1,
        "transitive": 8,
        "regression": 0,
        "external": 3
      },
      "total_estimated_effort_minutes": 85,
      "critical_path": ["checkout_process", "create_order", "stripe.charge"],
      "risk_summary": "MEDIUM: 1 breaking change in payment module requires careful testing"
    },
    "export": {
      "markdown_url": "/api/v1/projects/{id}/test-recommendations/{id}/export.md",
      "markdown": "..." // Inline markdown if requested
    }
  }

Response (400 Bad Request):
  {
    "error": "invalid_confidence_threshold",
    "message": "confidence_threshold must be between 0.0 and 1.0",
    "status": 400
  }
```

### 4.8 Markdown Export Template

**Format** (QA-friendly, copy-paste ready for Jira/Confluence):

```markdown
# QA Test Plan: feature/checkout-refactor

**Branch**: feature/checkout-refactor  
**Baseline**: main  
**Generated**: 2026-09-01 10:30 UTC  
**Status**: ✅ Ready for Testing  

---

## Executive Summary

| Metric | Value |
|--------|-------|
| **Files Changed** | 8 |
| **Functions Changed** | 5 |
| **Functions Impacted** | 43 |
| **Breaking Changes** | 1 |
| **Test Recommendations** | 12 |
| **Estimated Effort** | 85 minutes |
| **Risk Level** | 🟡 MEDIUM |

---

## Critical Path (Must Test)

1. `checkout_process()` — [DIRECT, Breaking Change, Confidence: 1.0]
2. `create_order()` — [TRANSITIVE D=1, Confidence: 0.85]
3. `stripe.charge()` — [EXTERNAL, Confidence: 0.88]

**Why**: checkout_process() added required 'currency' param → create_order() must pass it → Stripe API also changed.

---

## Test Recommendations (By Priority)

### Priority 1: Direct Tests (Confidence ≥ 1.0)

#### `checkout_process()` in payment/checkout.py
- **Change Type**: Modified (Breaking)
- **Change Detail**: Required parameter 'currency' added
- **Confidence**: 1.0 (100%)
- **Reason**: Function directly modified

**Test Scenarios**:
- [ ] Test new 'currency' parameter is required
- [ ] Test checkout succeeds with currency="USD"
- [ ] Test checkout fails gracefully if currency missing
- [ ] Test currency conversion logic (if applicable)
- [ ] Test backward compat: existing callers must add currency param

**Estimated Time**: 15 minutes

---

### Priority 2: Transitive Tests (Confidence: 0.71-0.95)

#### `create_order()` in order/service.py
- **Distance**: 1 (direct caller of checkout_process)
- **Confidence**: 0.85 (85%)
- **Change Type**: Transitive impact (Breaking)
- **Reason**: Calls checkout_process() which changed signature

**Test Scenarios**:
- [ ] Order creation with new checkout signature
- [ ] Currency flows correctly from create_order → checkout
- [ ] Error handling if checkout fails
- [ ] Multi-currency order handling

**Estimated Time**: 20 minutes

---

#### `process_subscription()` in subscription/service.py
- **Distance**: 2 (indirect caller)
- **Confidence**: 0.72 (72%)
- **Change Type**: Transitive impact (Breaking)
- **Reason**: Calls create_order() which calls checkout_process()

**Test Scenarios**:
- [ ] Subscription renewal with new currency requirement
- [ ] Currency defaults (subscription's default currency)
- [ ] Renewal fails gracefully if currency not set

**Estimated Time**: 15 minutes

---

### Priority 3: External API Tests

#### Stripe Integration
- **External Service**: stripe-api
- **Confidence**: 0.88 (88%)
- **Change**: checkout_process() now passes 'currency' parameter to stripe.charge()

**Test Scenarios**:
- [ ] Stripe charge succeeds with currency param
- [ ] Multi-currency charges work (USD, EUR, GBP)
- [ ] Webhook handling for new charge format
- [ ] Error handling if Stripe rejects new format
- [ ] Staging test: verify Stripe API accepts currency param

**Estimated Time**: 25 minutes

---

### Priority 4: Regression Tests (Confidence: 0.61-0.71)

_No historical bugs for affected functions. Regression tests not recommended unless previous issues found._

---

## Test Execution Order

**Suggested order** (dependencies respect function call graph):

1. **Block 1** (Critical): checkout_process() + Stripe integration (40 min)
   - These are blockers; test first
2. **Block 2** (High): create_order() (20 min)
   - Depends on Block 1 passing
3. **Block 3** (Medium): process_subscription(), other transitives (25 min)
   - Depends on Block 2 passing

**Total Time**: 85 minutes (assumes 0 bugs found; more if issues arise)

---

## Risk Assessment

**Risk Level**: 🟡 **MEDIUM**

**Why**:
- 1 breaking change (required 'currency' param) in critical payment module
- 3 layers of transitive impact (checkout → order → subscription)
- External API (Stripe) also changed

**Mitigations**:
- Test checkout_process() thoroughly (new param handling)
- Mock Stripe integration for controlled testing
- Run in staging with real-ish data (anonymized)

---

## Notes for QA

- **If tests pass**: Merge-ready from QA perspective
- **If tests fail**: 
  - Document failure in this PR as comment
  - Link to PR in `defect_history` so system learns
  - QA can manually mark PR as "containing bug fix" if failure is actually a legitimate fix
- **If confidence scores feel wrong**: Adjust "confidence_threshold" in request, or request manual override in UI

---

## Appendix: All Recommendations (Unfiltered)

[Full table with all 12 recommendations, sorted by confidence]

| Priority | Function | File | Type | Confidence | Effort | Break? |
|----------|----------|------|------|------------|--------|--------|
| 1 | checkout_process | payment/checkout.py | direct | 1.0 | 15 min | YES |
| 2 | create_order | order/service.py | transitive | 0.85 | 20 min | YES* |
| 3 | stripe.charge | - | external | 0.88 | 25 min | - |
| ... | ... | ... | ... | ... | ... | ... |

---

_Generated by CodeOracle QA Oracle v1.0_  
_Questions? Contact: qa-oracle@company.com_
```

### 4.9 Phase 3 Success Criteria

1. **Confidence Score Accuracy**: QA rates confidence scores on 30 branches
   - Success: ≥90% of "high confidence" (≥0.9) recommendations are actually necessary
   - Success: ≤10% of "low confidence" (<0.7) recommendations turn out to be unnecessary
   - Measurement: Post-test survey

2. **Bug-Fix Detection Accuracy**:
   - Success: ≥90% of bug-fix PRs auto-detected or manually marked
   - Success: ≤5% false positive rate (feature flagged as bug-fix)
   - Measurement: Audit random sample of PRs

3. **Test Plan Adoption**:
   - Success: ≥80% of QA use exported markdown for test planning
   - Success: Adoption score 4.0/5.0 or higher in survey
   - Measurement: Analytics + QA feedback

4. **Historical Learning**:
   - Success: After 2 months, defect_boost improves confidence accuracy by ≥5%
   - Measurement: A/B test with/without historical weighting

5. **Ranking Quality**:
   - Success: Top 5 recommendations cover ≥80% of actual bugs found in testing
   - Success: QA doesn't need to reorder recommendations
   - Measurement: Defect tracking correlation

---

## 5. Phase 4 Specification: Multi-Environment Comparison

### 5.1 Overview

**Goal**: Compare code changes across environment promotions (INT→PRE, PRE→PRO, INT→PRO) to assess promotion readiness.

**Input**: Two environment branches (e.g., `INT/main`, `PRE/main`)

**Output**: Merged impact analysis, delta (what's new), risk assessment

### 5.2 Environment Naming Convention

**Standard Branch Naming**:
```
INT/main    -- Integration environment (developers integrate features here)
PRE/main    -- Pre-production (staging, final validation before production)
PRO/main    -- Production (live)
```

**Aliases** (support variations):
- Environments may also use: `development`, `staging`, `production`
- System maps these to INT, PRE, PRO automatically

### 5.3 Comparison Algorithm

**Algorithm: `compare_environments(from_env, to_env, project_id)`**

```
Input: from_env (e.g., "INT"), to_env (e.g., "PRE")
Output: EnvironmentComparison object

Algorithm:
  // Step 1: Get branch references for each environment
  from_branch = resolve_env_branch(project_id, from_env)
  to_branch = resolve_env_branch(project_id, to_env)
  
  // Step 2: Compute impact for each branch
  from_analysis = compute_impact_analysis(project_id, from_branch, baseline="main")
  to_analysis = compute_impact_analysis(project_id, to_branch, baseline="main")
  
  // Step 3: Compute delta
  commits_from_to = git_log(from_branch..to_branch)  // Commits in to_branch not in from_branch
  commits_count = len(commits_from_to)
  
  // Step 4: Merge test recommendations
  from_recs = compute_test_recommendations(from_analysis)
  to_recs = compute_test_recommendations(to_analysis)
  
  merged_recs = union(from_recs, to_recs)  // Union: all tests from both
  
  // Step 5: Identify differences
  new_in_to = to_analysis.changed_symbols - from_analysis.changed_symbols
  removed_in_to = from_analysis.changed_symbols - to_analysis.changed_symbols
  
  // Step 6: Risk assessment
  risk_level = assess_risk(
    breaking_changes_in_to=count_breaking(to_recs),
    external_apis_changed=count_external_api_changes(to_analysis),
    commits_count=commits_count
  )
  
  return EnvironmentComparison(
    from_env, to_env,
    delta_commits=commits_count,
    from_analysis=from_analysis,
    to_analysis=to_analysis,
    merged_recs=merged_recs,
    new_in_to=new_in_to,
    risk_level=risk_level
  )

Complexity: O(Phase1 + Phase3) for each environment ≈ O(5 sec) total
```

### 5.4 Risk Assessment Scoring

**Algorithm: `assess_risk(breaking_changes, external_apis, commits)`**

```
Base Risk:
  low_baseline = 0.3
  medium_baseline = 0.5
  high_baseline = 0.7

Scoring:

  if breaking_changes > 0:
    risk += 0.3  // Breaking changes are high-risk
  
  if external_apis > 0:
    risk += 0.2  // External API changes add risk
  
  if commits > 100:
    risk += 0.1  // Large changesets harder to validate
  elif commits > 50:
    risk += 0.05
  
  if risk < 0.4:
    return GREEN ("Low risk, ready to promote")
  elif risk < 0.6:
    return YELLOW ("Medium risk, recommend testing below")
  else:
    return RED ("High risk, recommend extended testing or delay")

Examples:

  Scenario A: 0 breaking changes, 0 external APIs, 10 commits
    risk = 0.3 + 0 + 0 + 0 = 0.3 → GREEN
  
  Scenario B: 1 breaking change, 2 external API changes, 50 commits
    risk = 0.3 + 0.3 + 0.2 + 0.05 = 0.85 → RED
  
  Scenario C: 0 breaking changes, 1 external API change, 30 commits
    risk = 0.3 + 0 + 0.2 + 0 = 0.5 → YELLOW
```

### 5.5 Phase 4 API Endpoint

```
POST /api/v1/projects/{project_id}/environment-comparison

Request:
  {
    "from_env": "INT",
    "to_env": "PRE",
    "include_test_recs": true
  }

Response (200 OK):
  {
    "id": "envcomp_20260901_xyz",
    "comparison": {
      "from_environment": "INT",
      "to_environment": "PRE",
      "from_branch": "INT/main",
      "to_branch": "PRE/main",
      "delta": {
        "commits_in_delta": 23,
        "files_changed": 47,
        "functions_changed": 18,
        "functions_impacted": 95,
        "breaking_changes": 1,
        "deprecations": 2,
        "external_apis_touched": 3
      },
      "risk_assessment": {
        "level": "MEDIUM",  // GREEN, YELLOW, RED
        "score": 0.52,
        "reasoning": "1 breaking change in payment module, 1 external API change"
      },
      "summary": {
        "deployment_readiness": "⚠️ Requires focused QA testing",
        "recommendation": "Promote with caution; validate payment module thoroughly"
      }
    },
    "merged_test_recommendations": {
      "total": 47,
      "by_type": {
        "direct": 5,
        "transitive": 30,
        "regression": 8,
        "external": 4
      },
      "estimated_effort_minutes": 180
    },
    "environment_delta": {
      "new_in_target_env": [
        {
          "symbol": "checkout_v2",
          "file": "payment/checkout.py",
          "branch_status": "PRE/main only"
        }
      ],
      "removed_in_target_env": [],
      "common": [
        {
          "symbol": "create_order",
          "status": "present in both, same version"
        }
      ]
    }
  }
```

### 5.6 Phase 4 Success Criteria

1. **Risk Assessment Accuracy**: Manually review 20 environment comparisons
   - Success: ≥90% correct risk level (GREEN/YELLOW/RED)
   - Measurement: Audit against actual post-promotion issues

2. **Comparison Performance**: INT→PRE comparison on typical sprint (50 commits)
   - Success: Response time < 3 seconds
   - Measurement: Load test

3. **Delta Accuracy**: Verify that merged recommendations cover all changes
   - Success: QA confirms no missing tests after using comparison
   - Measurement: Post-promotion validation

---

## 6. Phase 5 Specification: Dashboard UI & Markdown Export

### 6.1 Component Hierarchy

**React Component Tree**:

```
<CodeOracleApp>
  ├── <Header>
  │   ├── logo + title
  │   └── user menu
  ├── <MainNav>
  │   ├── "Branch Analysis"
  │   ├── "Test Recommendations"
  │   ├── "Environment Comparison"
  │   └── "Learning History"
  └── <PageContainer>
      ├── <BranchAnalysisView>          // Phase 1+2 visualization
      │   ├── <DependencyGraph>        // 3D force-graph
      │   ├── <SymbolTable>            // Changed symbols list
      │   └── <DetailPanel>            // Symbol details on select
      ├── <TestRecommendationsView>    // Phase 3
      │   ├── <RecommendationList>     // Sorted by priority
      │   ├── <FilterBar>              // Filter by type/confidence
      │   └── <MarkdownExportButton>
      ├── <EnvironmentComparisonView>  // Phase 4
      │   ├── <ComparisonSelector>     // Choose envs
      │   ├── <RiskBadge>              // RED/YELLOW/GREEN
      │   └── <DeltaView>              // What's new
      └── <LearningLoopUI>             // Mark bug-fix flow
          ├── <BugFixCheckbox>         // "Was this a bug fix?"
          └── <DefectHistoryViewer>    // Past bugs
```

### 6.2 Branch Analysis View

**Features**:
1. **Dependency Graph Visualization**
   - Nodes: Changed symbols (yellow), impacted symbols (purple), external services (red)
   - Edges: Call relationships, labeled with distance + confidence
   - 3D force-graph (reuse existing CodeOracle graph library)
   - Zoom/pan, node clicking shows details

2. **Symbol Table**
   - Columns: Name | File | Type | Change | Confidence | Breaking?
   - Sortable, filterable
   - Click row → show details (signature diff, etc.)

3. **Detail Panel**
   - Old signature vs new signature (syntax-highlighted)
   - All impacted callers (pagination)
   - Deprecation marker (if deprecated)
   - External API changes (if any)

**Interaction Flow**:
```
1. User selects project + branch
2. System loads Phase 1 ImpactAnalysis
3. Render dependency graph (takes ~1 sec to layout 1000 nodes)
4. User clicks on a node
5. Detail panel updates instantly
6. User can drill down: click impacted function to see its dependents
```

### 6.3 Test Recommendations View

**Features**:
1. **Recommendation List**
   - Priority column (1, 2, 3, ...)
   - Function name + file
   - Confidence score (visual bar 0%-100%)
   - Test type badge (DIRECT, TRANSITIVE, REGRESSION, EXTERNAL)
   - Estimated effort (15 min, 20 min, ...)
   - Test scenarios (collapsible)

2. **Filters**
   - Type: dropdown (All, Direct, Transitive, Regression, External)
   - Confidence threshold: slider (0.0 to 1.0)
   - Show broken changes only: toggle
   - Sort by: Confidence, Effort, Type, Name

3. **Markdown Export**
   - Button: "Export as Markdown"
   - Downloads: test-plan-{branch}-{date}.md
   - Or copy to clipboard

**Interaction Flow**:
```
1. User selects branch → loads Phase 3 TestRecommendations
2. Recommendations render sorted by confidence
3. User filters: show only confidence >= 0.8, type=DIRECT
4. View updates instantly (client-side filtering)
5. User clicks "Export" → downloads markdown (or copies)
6. User pastes into Jira story
```

### 6.4 Environment Comparison View

**Features**:
1. **Selector**
   - Dropdown: "From ENV" (INT, PRE, PRO)
   - Dropdown: "To ENV" (PRE, PRO)
   - Button: "Compare"

2. **Risk Badge**
   - Large, prominent: 🟢 GREEN | 🟡 YELLOW | 🔴 RED
   - Reasoning text below

3. **Delta View**
   - Summary metrics: files changed, functions changed, breaking changes
   - "New in target env" list (with links to PR)
   - "Removed in target env" list
   - Merged recommendations (for QA to validate before promotion)

**Interaction Flow**:
```
1. User selects From=INT, To=PRE
2. System calls Phase 4 endpoint
3. Risk badge displays with color
4. Delta shows what's new in PRE
5. User reviews test recommendations
6. User can approve promotion or mark as "needs more testing"
```

### 6.5 Learning Loop UI

**Bug-Fix Marking Flow**:
```
1. User views Test Recommendations for "feature/checkout-refactor"
2. Section: "Was this a bug fix?"
   - [ ] Yes, this PR fixes a bug
3. System shows:
   - Auto-detected keywords (if any): ["bug", "fix"]
   - Suggested: "Treat as bug-fix"
4. User confirms → system updates defect_history for all changed functions
5. Next PR touching same functions gets boosted confidence scores
```

**Defect History Viewer**:
```
Function: create_order

Prior Bugs:
  - 2024-01-15: Null pointer exception on missing order.currency
  - 2024-03-22: Timeout handling in stripe integration
  - 2024-08-10: Edge case in multi-currency orders

Total: 3 bugs
Defect boost: 1.6x (20% boost per bug, capped at 2.0x)

When testing current branch with changes to create_order:
  Base confidence: 0.85 (distance 1)
  With defect boost: 0.85 × 1.6 = 1.36 → capped at 1.0
  → QA sees: Confidence 1.0 with note "Historical: 3 prior bugs"
```

### 6.6 Accessibility Requirements

**WCAG 2.1 Level AA Compliance**:
- Keyboard navigation: Tab through all controls, Enter to activate
- Screen reader support: aria-labels, semantic HTML, ARIA roles
- Color not sole indicator: Risk badge has icon + text, not color only
- Contrast: ≥4.5:1 text/background
- Focus visible: Clear focus ring on all interactive elements

**Keyboard Shortcuts**:
```
/ — Focus search
g b — Go to Branch Analysis
g t — Go to Test Recommendations
g e — Go to Environment Comparison
g l — Go to Learning Loop
? — Help menu
```

### 6.7 Performance Requirements

**Client-Side**:
- Initial load: <2 seconds (JS bundle + data fetch)
- Graph render (1000 nodes): <1 second
- Filter/sort: <100ms (instant feel)
- Export markdown: <500ms

**Server-Side**:
- Phase 1 endpoint: <2 sec (90th percentile)
- Phase 3 endpoint: <2 sec (90th percentile)
- Phase 4 endpoint: <3 sec (90th percentile)

**Monitoring**:
- Log all API latencies
- Alert if P95 latency > 2x SLA
- Monthly: Review slowest 10% of requests, optimize

---

### 6.8 Phase 5 Success Criteria

1. **UI Response Time**:
   - Success: Filter/sort updates < 100ms
   - Success: Graph loads < 1 second for 1000 nodes
   - Measurement: Performance monitor in browser DevTools

2. **Usability**:
   - Success: QA survey: "Test plan is clearer than before" ≥ 4.5/5
   - Success: Time to export markdown < 10 seconds
   - Measurement: UX survey + usage analytics

3. **Accessibility**:
   - Success: Keyboard navigation passes WCAG 2.1 audit
   - Success: Screen reader compatible (tested with NVDA)
   - Measurement: Accessibility scanner + manual testing

4. **Adoption**:
   - Success: ≥80% of QA use exported markdown
   - Success: ≥60% of QA use risk badge for promotion decisions
   - Measurement: Analytics + feedback surveys

---

## 7. Data Model Specifications

### 7.1 Complete SQL DDL

```sql
-- Phase 1: Impact Analysis
CREATE TABLE branch_impact_analyses (
  id BIGSERIAL PRIMARY KEY,
  project_id UUID NOT NULL REFERENCES projects(id),
  branch VARCHAR(255) NOT NULL,
  baseline VARCHAR(255) NOT NULL DEFAULT 'main',
  computed_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
  status VARCHAR(50) NOT NULL DEFAULT 'pending',
  is_bug_fix BOOLEAN,
  is_bug_fix_manual BOOLEAN DEFAULT false,
  error_message TEXT,
  created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
  updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
  
  UNIQUE(project_id, branch, baseline),
  INDEX(project_id, created_at DESC),
  INDEX(status)
);

CREATE TABLE symbol_changes (
  id BIGSERIAL PRIMARY KEY,
  analysis_id BIGINT NOT NULL REFERENCES branch_impact_analyses(id) ON DELETE CASCADE,
  project_id UUID NOT NULL,
  branch VARCHAR(255) NOT NULL,
  symbol_name VARCHAR(512) NOT NULL,
  symbol_type VARCHAR(50),
  language VARCHAR(50),
  file_path VARCHAR(512) NOT NULL,
  change_type VARCHAR(20) NOT NULL,
  old_signature TEXT,
  new_signature TEXT,
  created_at TIMESTAMP DEFAULT NOW(),
  
  UNIQUE(analysis_id, symbol_name, file_path),
  INDEX(analysis_id),
  INDEX(project_id, branch),
  FULLTEXT INDEX(symbol_name)
);

CREATE TABLE impact_nodes (
  id BIGSERIAL PRIMARY KEY,
  analysis_id BIGINT NOT NULL REFERENCES branch_impact_analyses(id) ON DELETE CASCADE,
  project_id UUID NOT NULL,
  source_symbol_id BIGINT NOT NULL REFERENCES symbol_changes(id),
  source_symbol_name VARCHAR(512),
  target_symbol_name VARCHAR(512),
  target_file_path VARCHAR(512),
  distance INT NOT NULL,
  confidence DECIMAL(5,4),
  call_frequency VARCHAR(50),
  call_count INT DEFAULT 1,
  created_at TIMESTAMP DEFAULT NOW(),
  
  INDEX(analysis_id, distance),
  INDEX(confidence DESC),
  UNIQUE(analysis_id, source_symbol_name, target_symbol_name)
);

-- Phase 2: Contract Analysis (extends symbol_changes)
CREATE TABLE contract_analyses (
  id BIGSERIAL PRIMARY KEY,
  symbol_change_id BIGINT NOT NULL UNIQUE REFERENCES symbol_changes(id) ON DELETE CASCADE,
  classification VARCHAR(50),
  classification_reason TEXT,
  breaking_reason VARCHAR(255),
  params_added JSON,
  params_removed JSON,
  params_type_changed JSON,
  return_type_changed BOOLEAN,
  exceptions_added JSON,
  exceptions_removed JSON,
  created_at TIMESTAMP DEFAULT NOW(),
  
  INDEX(symbol_change_id)
);

CREATE TABLE deprecation_info (
  id BIGSERIAL PRIMARY KEY,
  symbol_change_id BIGINT NOT NULL UNIQUE REFERENCES symbol_changes(id) ON DELETE CASCADE,
  is_deprecated BOOLEAN,
  message TEXT,
  replacement VARCHAR(512),
  deprecated_since VARCHAR(50),
  removal_version VARCHAR(50),
  created_at TIMESTAMP DEFAULT NOW(),
  
  INDEX(symbol_change_id)
);

CREATE TABLE external_api_calls (
  id BIGSERIAL PRIMARY KEY,
  symbol_change_id BIGINT NOT NULL REFERENCES symbol_changes(id) ON DELETE CASCADE,
  external_service VARCHAR(255),
  old_call_signature TEXT,
  new_call_signature TEXT,
  change_type VARCHAR(50),
  severity VARCHAR(50),
  created_at TIMESTAMP DEFAULT NOW(),
  
  INDEX(symbol_change_id),
  INDEX(external_service)
);

-- Phase 3: Test Recommendations
CREATE TABLE test_recommendations (
  id BIGSERIAL PRIMARY KEY,
  analysis_id BIGINT NOT NULL REFERENCES branch_impact_analyses(id) ON DELETE CASCADE,
  project_id UUID NOT NULL,
  priority INT,
  test_type VARCHAR(50),
  function_name VARCHAR(512),
  file_path VARCHAR(512),
  language VARCHAR(50),
  confidence DECIMAL(5,4),
  reason TEXT,
  distance INT,
  call_frequency VARCHAR(50),
  test_scenarios JSON,
  estimated_effort_minutes INT,
  created_at TIMESTAMP DEFAULT NOW(),
  
  INDEX(analysis_id, priority),
  INDEX(confidence DESC)
);

-- Phase 3: Historical defect tracking
CREATE TABLE defect_history (
  id BIGSERIAL PRIMARY KEY,
  project_id UUID NOT NULL,
  function_name VARCHAR(512) NOT NULL,
  file_path VARCHAR(512),
  bug_count INT DEFAULT 0,
  last_bug_date DATE,
  bug_dates JSON,
  created_at TIMESTAMP DEFAULT NOW(),
  updated_at TIMESTAMP DEFAULT NOW(),
  
  UNIQUE(project_id, function_name),
  INDEX(project_id, bug_count DESC),
  INDEX(last_bug_date)
);

-- Phase 4: Environment Comparison
CREATE TABLE environment_comparisons (
  id BIGSERIAL PRIMARY KEY,
  project_id UUID NOT NULL,
  from_env VARCHAR(50),
  to_env VARCHAR(50),
  from_analysis_id BIGINT REFERENCES branch_impact_analyses(id),
  to_analysis_id BIGINT REFERENCES branch_impact_analyses(id),
  delta_commits INT,
  risk_level VARCHAR(50),
  risk_score DECIMAL(5,2),
  created_at TIMESTAMP DEFAULT NOW(),
  
  INDEX(project_id, created_at DESC),
  INDEX(risk_level)
);

-- Indices for common queries
CREATE INDEX idx_analyses_by_project ON branch_impact_analyses(project_id, created_at DESC);
CREATE INDEX idx_impact_by_confidence ON impact_nodes(project_id, confidence DESC);
CREATE INDEX idx_defect_by_project ON defect_history(project_id, bug_count DESC);
```

### 7.2 Data Retention Policy

- **Active analyses** (last 30 days): Keep all
- **Archive** (30-180 days): Keep metadata, compress detailed records
- **Delete** (>180 days): Purge unless project has custom retention
- **Sensitive data**: Remove credentials, PII from stored signatures if applicable

### 7.3 Relationships Diagram (ASCII)

```
┌──────────────────────────────────────┐
│ branch_impact_analyses               │ (Phase 1 root)
│ ├─ project_id (FK)                   │
│ ├─ branch, baseline                  │
│ ├─ status (pending/processing/done)  │
│ └─ is_bug_fix (learning loop flag)   │
└──────────────────────────────────────┘
           │
           ├─→ symbol_changes (1:N)
           │   ├─ symbol_name, type
           │   ├─ old_signature, new_signature
           │   └─ change_type (added/modified/deleted)
           │        │
           │        ├─→ contract_analyses (1:1, Phase 2)
           │        │   ├─ classification (breaking/compatible)
           │        │   ├─ params_added, return_type_changed
           │        │   └─ breaking_reason
           │        │
           │        ├─→ deprecation_info (1:1, Phase 2)
           │        │   ├─ is_deprecated
           │        │   └─ deprecation_message, replacement
           │        │
           │        └─→ external_api_calls (1:N, Phase 2)
           │            ├─ external_service
           │            └─ old_call vs new_call
           │
           ├─→ impact_nodes (1:N)
           │   ├─ source_symbol_id → symbol_changes
           │   ├─ distance, confidence
           │   └─ call_frequency
           │
           └─→ test_recommendations (1:N, Phase 3)
               ├─ test_type (direct/transitive/regression/external)
               ├─ confidence, priority
               └─ test_scenarios, estimated_effort_minutes

┌──────────────────────────────────────┐
│ defect_history (global, not per PR)  │ (Phase 3 learning)
│ ├─ project_id, function_name         │
│ ├─ bug_count, bug_dates              │
│ └─ last_bug_date                     │
└──────────────────────────────────────┘

┌──────────────────────────────────────┐
│ environment_comparisons (Phase 4)    │
│ ├─ from_env, to_env                  │
│ ├─ from_analysis_id → analyses       │
│ ├─ to_analysis_id → analyses         │
│ ├─ delta_commits                     │
│ └─ risk_level                        │
└──────────────────────────────────────┘
```

---

## 8. API Contract Summary

### 8.1 All Endpoints

```
Phase 1: Branch Diff Analysis & Impact Propagation

  POST /api/v1/projects/{project_id}/impact-analysis
    Request: { branch, baseline, depth, page_size, page }
    Response: ImpactAnalysis { changed_symbols, pagination, ... }
    Status: 200 OK | 400 Bad Request | 404 Not Found | 500 Server Error

Phase 2: Contract & Deprecation Detection

  [Included in Phase 1 response; no separate endpoint]
  Extended fields: contract_analysis, deprecation_info, external_api_calls
  Status: 200 OK | 400 Bad Request | 404 Not Found | 500 Server Error

Phase 3: QA Test Recommendations

  POST /api/v1/projects/{project_id}/test-recommendations
    Request: { branch, baseline, confidence_threshold, include_regression, limit }
    Response: TestRecommendations { test_plan, summary, export, ... }
    Status: 200 OK | 400 Bad Request | 404 Not Found | 500 Server Error
  
  GET /api/v1/projects/{project_id}/test-recommendations/{analysis_id}/export.md
    Response: Markdown-formatted test plan
    Status: 200 OK | 404 Not Found | 500 Server Error

Phase 4: Multi-Environment Comparison

  POST /api/v1/projects/{project_id}/environment-comparison
    Request: { from_env, to_env, include_test_recs }
    Response: EnvironmentComparison { comparison, merged_recs, delta, ... }
    Status: 200 OK | 400 Bad Request | 404 Not Found | 500 Server Error

Phase 5: Dashboard + Markdown Export

  GET /api/v1/dashboard (Served by frontend static assets)
  
  Additional endpoints (utility):
  
  POST /api/v1/projects/{project_id}/learning/mark-bugfix
    Request: { branch, is_bug_fix }
    Response: { status, updated_defect_history }
    Status: 200 OK | 404 Not Found | 500 Server Error
  
  GET /api/v1/projects/{project_id}/learning/defect-history/{function_name}
    Response: DefectHistory { bug_count, bug_dates, last_bug_date }
    Status: 200 OK | 404 Not Found | 500 Server Error
```

### 8.2 Error Response Schema

**Common Error Format**:
```json
{
  "error": "error_code",
  "message": "Human-readable message",
  "status": 400,
  "request_id": "req_abc123",
  "timestamp": "2026-09-01T10:15:30.000Z",
  "details": { ... }  // Optional, error-specific details
}
```

**HTTP Status Codes**:
- **200 OK**: Request succeeded
- **202 Accepted**: Async job queued (polling endpoint provided)
- **400 Bad Request**: Invalid parameters
- **404 Not Found**: Resource not found
- **409 Conflict**: Data conflict (e.g., branch already analyzed)
- **429 Too Many Requests**: Rate limit exceeded (see below)
- **500 Internal Server Error**: Server error

**Rate Limiting**:
```
Default: 100 requests/minute per project
Burst: 20 requests/second
Headers:
  X-RateLimit-Limit: 100
  X-RateLimit-Remaining: 87
  X-RateLimit-Reset: 2026-09-01T10:16:30.000Z
```

---

## 9. Success Criteria & Testing (All Phases)

### 9.1 Phase 1 Success Criteria (8 measurable)

1. ✅ **Symbol Detection Accuracy**: ≥18/20 branches detect 100% of changed functions
2. ✅ **Confidence Scoring**: ≥85% of high-confidence impacted functions confirmed necessary
3. ✅ **Performance**: P95 latency < 2 seconds for typical PR (8 files, 5 symbols, 50 impacted)
4. ✅ **Pagination**: Results identical to unpaginated, no duplicates across pages
5. ✅ **Edge Cases**: Orphaned symbols, cycles, self-loops handled gracefully
6. ✅ **Error Handling**: Git failure returns 500, missing branch returns 404 (not corrupted 200)
7. ✅ **Determinism**: Running Phase 1 twice on same branch returns identical results
8. ✅ **Caching**: Second request for same (project, branch, baseline) returns within 50ms

### 9.2 Phase 2 Success Criteria (4 measurable)

1. ✅ **Breaking Change Classification**: ≥95% correct (50 known changes tested)
2. ✅ **Deprecation Detection**: 100% of marked deprecations found
3. ✅ **External API Detection**: 100% of external calls (Stripe, AWS, Redis) detected
4. ✅ **Performance**: Contract analysis adds <200ms total time

### 9.3 Phase 3 Success Criteria (6 measurable)

1. ✅ **Confidence Accuracy**: ≥90% of recommendations rated as necessary by QA
2. ✅ **Bug-Fix Detection**: ≥90% of bug-fix PRs detected (auto or manual); ≤5% false positives
3. ✅ **Test Plan Adoption**: ≥80% of QA use exported markdown; 4.0/5.0 usability rating
4. ✅ **Historical Learning**: 2+ months, defect boost improves accuracy by ≥5%
5. ✅ **Ranking Quality**: Top 5 recommendations cover ≥80% of actual bugs found
6. ✅ **Performance**: Response time < 2 seconds P95

### 9.4 Phase 4 Success Criteria (3 measurable)

1. ✅ **Risk Assessment**: ≥90% correct risk level (20 comparisons, audit against actual issues)
2. ✅ **Performance**: INT→PRE comparison < 3 seconds
3. ✅ **Accuracy**: QA confirms no missing tests when using comparison

### 9.5 Phase 5 Success Criteria (4 measurable)

1. ✅ **UI Performance**: Filter/sort < 100ms, graph render < 1 sec for 1000 nodes
2. ✅ **Usability**: QA survey ≥4.5/5; "test plan is clearer than before"
3. ✅ **Accessibility**: WCAG 2.1 Level AA pass; keyboard nav + screen reader compatible
4. ✅ **Adoption**: ≥80% use markdown export; ≥60% use risk badge for decisions

### 9.6 Cross-Phase Integration Tests

**E2E Test Scenario 1: Full Flow**
```
1. Create feature branch with 3 changed functions
2. Phase 1: Detect 3 changed, 15 impacted
3. Phase 2: Classify 1 as breaking, 2 as compatible
4. Phase 3: Generate 12 test recommendations
5. Phase 5: Export markdown, verify QA can copy to Jira
6. Phase 3 (Learning): Mark as bug-fix
7. Verify defect_history updated for 3 functions
8. Next PR touching same functions: verify confidence boosted
```

**E2E Test Scenario 2: Multi-Environment Promotion**
```
1. INT/main has 5 changed functions
2. PRE/main has 8 changed functions (includes INT's 5 + 3 new)
3. Phase 4 Comparison: delta shows 3 new in PRE
4. Risk assessment: YELLOW (1 breaking change)
5. Merged test recommendations: cover all 8
6. QA reviews, approves PRE→PRO promotion
```

---

## Conclusion

This specification document defines **testable, measurable contracts** for all 5 phases of CodeOracle QA Oracle. Each phase:

- Has exact algorithms (pseudo-code)
- Specifies data models (SQL DDL)
- Defines API endpoints (JSON schema)
- Lists success criteria (≥4 measurable per phase)
- Includes worked examples with real numbers
- Handles error cases explicitly

**Ready for Design & Implementation Phase** with zero ambiguity about requirements.

---

**Document Metadata**:
- Version: 1.0
- Status: Formal Specification (Final)
- Date: 2026-09-01
- Next Phase: Design (Architecture decisions, deployment strategy, performance tuning)
- Maintainer: QA Oracle Team
