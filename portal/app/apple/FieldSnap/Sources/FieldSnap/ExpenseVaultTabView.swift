// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

#if canImport(SwiftUI)
import Foundation
import SwiftUI
import FieldSnapCore

struct ExpenseVaultTabView: View {
    @Bindable var store: FieldSnapStore
    @State private var searchText: String = ""
    @State private var selectedCategory: ExpenseCategory? = nil
    @State private var showAddSheet = false

    private var filteredExpenses: [ExpenseEntry] {
        ExpenseVaultStore.filter(store.expenses, query: searchText, category: selectedCategory)
    }

    private var summary: ExpenseVaultSummary {
        ExpenseVaultStore.summarize(filteredExpenses)
    }

    var body: some View {
        NavigationStack {
            List {
                Section("Vault Summary") {
                    if summary.currencyTotals.isEmpty {
                        Text("No expenses logged yet. Tap + to record a travel or seller receipt offline.")
                            .font(.subheadline)
                            .foregroundStyle(.secondary)
                    } else {
                        ForEach(summary.currencyTotals) { bucket in
                            HStack {
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(bucket.currency)
                                        .font(.headline)
                                    Text("\(bucket.count) entries · \(String(format: "%.2f", bucket.reimbursableTotal)) reimbursable")
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                }
                                Spacer()
                                Text(String(format: "%.2f %@", bucket.total, bucket.currency))
                                    .font(.headline.monospacedDigit())
                                    .foregroundStyle(FieldTheme.amber)
                            }
                        }
                        LabeledContent("Scrubbed Receipts Linked", value: "\(summary.scrubbedReceiptCount)")
                    }
                }

                Section("Export Offline Vault") {
                    let csvText = ExpenseVaultStore.exportCSV(filteredExpenses)
                    let mdText = ExpenseVaultStore.exportMarkdown(filteredExpenses)
                    HStack(spacing: 12) {
                        ShareLink(item: csvText, subject: Text("FieldSnap Expense CSV")) {
                            Label("Export CSV", systemImage: "tablecells")
                                .frame(maxWidth: .infinity)
                        }
                        .buttonStyle(.borderedProminent)
                        .tint(FieldTheme.amber)
                        .disabled(filteredExpenses.isEmpty)

                        ShareLink(item: mdText, subject: Text("FieldSnap Expense Report")) {
                            Label("Markdown", systemImage: "doc.plaintext")
                                .frame(maxWidth: .infinity)
                        }
                        .buttonStyle(.bordered)
                        .disabled(filteredExpenses.isEmpty)
                    }
                    .padding(.vertical, 4)
                }

                Section("Filter") {
                    Picker("Category", selection: $selectedCategory) {
                        Text("All Categories").tag(Optional<ExpenseCategory>.none)
                        ForEach(ExpenseCategory.allCases) { cat in
                            Text(cat.displayName).tag(Optional(cat))
                        }
                    }
                }

                Section("Expenses (\(filteredExpenses.count))") {
                    ForEach(filteredExpenses) { entry in
                        HStack(alignment: .top, spacing: 12) {
                            Image(systemName: entry.category.sfSymbol)
                                .font(.title3)
                                .foregroundStyle(FieldTheme.amber)
                                .frame(width: 28)

                            VStack(alignment: .leading, spacing: 3) {
                                HStack {
                                    Text(entry.title)
                                        .font(.subheadline.weight(.semibold))
                                    Spacer()
                                    Text(String(format: "%.2f %@", entry.amount, entry.currency))
                                        .font(.subheadline.monospacedDigit().bold())
                                }

                                Text("\(entry.merchant) · \(entry.category.displayName)")
                                    .font(.caption)
                                    .foregroundStyle(.secondary)

                                HStack(spacing: 6) {
                                    if !entry.tripOrListingTag.isEmpty {
                                        Text(entry.tripOrListingTag)
                                            .font(.caption2)
                                            .padding(.horizontal, 6)
                                            .padding(.vertical, 2)
                                            .background(.quaternary)
                                            .clipShape(Capsule())
                                    }
                                    if entry.receiptScrubbed {
                                        Label("GPS Scrubbed", systemImage: "checkmark.shield.fill")
                                            .font(.caption2)
                                            .foregroundStyle(FieldTheme.green)
                                    }
                                    if entry.isReimbursable {
                                        Text("Reimbursable")
                                            .font(.caption2)
                                            .foregroundStyle(FieldTheme.amber)
                                    }
                                }
                            }
                        }
                        .padding(.vertical, 2)
                        .swipeActions(edge: .trailing) {
                            Button(role: .destructive) {
                                store.deleteExpense(entry.id)
                            } label: {
                                Label("Delete", systemImage: "trash")
                            }
                            Button {
                                store.toggleReimbursable(entry.id)
                            } label: {
                                Label(entry.isReimbursable ? "Personal" : "Reimbursable", systemImage: "arrow.triangle.2.circlepath")
                            }
                            .tint(FieldTheme.amber)
                        }
                    }
                }
            }
            .searchable(text: $searchText, prompt: "Search merchant, tag, or notes")
            .navigationTitle("Expense CSV Vault")
            .toolbar {
                ToolbarItem(placement: .primaryAction) {
                    Button {
                        showAddSheet = true
                    } label: {
                        Label("Add Expense", systemImage: "plus")
                    }
                    .accessibilityLabel("Add a new offline expense entry")
                }
            }
            .sheet(isPresented: $showAddSheet) {
                AddExpenseSheet { newEntry in
                    store.addExpense(newEntry)
                }
            }
        }
    }
}

private struct AddExpenseSheet: View {
    @Environment(\.dismiss) private var dismiss
    let onSave: (ExpenseEntry) -> Void

    @State private var title = ""
    @State private var merchant = ""
    @State private var amountText = ""
    @State private var currency = "USD"
    @State private var category: ExpenseCategory = .shipping
    @State private var expenseDate = Date()
    @State private var tripTag = ""
    @State private var receiptScrubbed = true
    @State private var isReimbursable = true
    @State private var notes = ""

    private let currencies = ["USD", "EUR", "GBP", "CAD", "AUD", "JPY"]

    var body: some View {
        NavigationStack {
            Form {
                Section("Details") {
                    TextField("Title (e.g. USPS Priority Shipping)", text: $title)
                    TextField("Merchant (e.g. USPS, Delta, Goodwill)", text: $merchant)
                    HStack {
                        TextField("Amount", text: $amountText)
                            #if canImport(UIKit)
                            .keyboardType(.decimalPad)
                            #endif
                        Picker("Currency", selection: $currency) {
                            ForEach(currencies, id: \.self) { code in
                                Text(code).tag(code)
                            }
                        }
                        .labelsHidden()
                    }
                    Picker("Category", selection: $category) {
                        ForEach(ExpenseCategory.allCases) { cat in
                            Text(cat.displayName).tag(cat)
                        }
                    }
                    DatePicker("Date", selection: $expenseDate, displayedComponents: .date)
                }

                Section("Tracking & Privacy") {
                    TextField("Trip or Listing Tag (e.g. eBay-104)", text: $tripTag)
                    Toggle("Receipt Photo EXIF/GPS Scrubbed", isOn: $receiptScrubbed)
                    Toggle("Reimbursable / Business Deduction", isOn: $isReimbursable)
                    TextField("Notes", text: $notes, axis: .vertical)
                        .lineLimit(2...4)
                }
            }
            .navigationTitle("New Expense")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") {
                        let parsedAmount = Double(amountText.replacingOccurrences(of: ",", with: ".")) ?? 0
                        let entry = ExpenseEntry(
                            expenseDate: expenseDate,
                            title: title.trimmingCharacters(in: .whitespacesAndNewlines),
                            merchant: merchant.trimmingCharacters(in: .whitespacesAndNewlines),
                            category: category,
                            amount: max(0, parsedAmount),
                            currency: currency,
                            tripOrListingTag: tripTag.trimmingCharacters(in: .whitespacesAndNewlines),
                            receiptScrubbed: receiptScrubbed,
                            notes: notes.trimmingCharacters(in: .whitespacesAndNewlines),
                            isReimbursable: isReimbursable
                        )
                        onSave(entry)
                        dismiss()
                    }
                    .disabled(title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || (Double(amountText.replacingOccurrences(of: ",", with: ".")) ?? 0) <= 0)
                }
            }
        }
    }
}
#endif
