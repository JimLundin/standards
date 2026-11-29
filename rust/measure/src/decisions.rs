use std::mem::discriminant;

use proc_macro2::{Delimiter, Group, TokenStream, TokenTree};
use syn::parse::Parser as _;
use syn::punctuated::Punctuated;
use syn::visit::{self, Visit};
use syn::{
    Attribute, BinOp, Block, Expr, ExprBinary, ExprForLoop, ExprIf, ExprMatch,
    ExprWhile, File, Ident, ImplItemFn, Item, ItemFn, ItemImpl, ItemMod, Local,
    Macro, PatGuard, Stmt, Token, TraitItemFn,
};

#[derive(Debug, PartialEq, Eq)]
pub struct Function {
    pub name: String,
    pub line: usize,
    pub decisions: usize,
}

pub fn functions(file: &File) -> Vec<Function> {
    let mut found = Functions::default();
    found.visit_file(file);
    found.0
}

pub fn is_test(attrs: &[Attribute]) -> bool {
    attrs
        .iter()
        .any(|attr| is_test_attribute(attr) || is_cfg_test(attr))
}

fn is_test_attribute(attr: &Attribute) -> bool {
    attr.path()
        .segments
        .last()
        .is_some_and(|segment| segment.ident == "test")
}

fn is_cfg_test(attr: &Attribute) -> bool {
    attr.path().is_ident("cfg")
        && attr
            .parse_args::<Ident>()
            .is_ok_and(|ident| ident == "test")
}

#[derive(Default)]
struct Functions(Vec<Function>);

impl<'ast> Visit<'ast> for Functions {
    fn visit_item_fn(&mut self, item: &'ast ItemFn) {
        if !is_test(&item.attrs) {
            self.0.push(measured(&item.sig.ident, &item.block));
            visit::visit_item_fn(self, item);
        }
    }

    fn visit_impl_item_fn(&mut self, item: &'ast ImplItemFn) {
        if !is_test(&item.attrs) {
            self.0.push(measured(&item.sig.ident, &item.block));
            visit::visit_impl_item_fn(self, item);
        }
    }

    fn visit_trait_item_fn(&mut self, item: &'ast TraitItemFn) {
        if let Some(block) = &item.default
            && !is_test(&item.attrs)
        {
            self.0.push(measured(&item.sig.ident, block));
            visit::visit_trait_item_fn(self, item);
        }
    }

    fn visit_item_mod(&mut self, item: &'ast ItemMod) {
        if !is_test(&item.attrs) {
            visit::visit_item_mod(self, item);
        }
    }

    fn visit_item_impl(&mut self, item: &'ast ItemImpl) {
        if !is_test(&item.attrs) {
            visit::visit_item_impl(self, item);
        }
    }
}

fn measured(name: &Ident, block: &Block) -> Function {
    Function {
        name: name.to_string(),
        line: name.span().start().line,
        decisions: counted(|counter| counter.visit_block(block)),
    }
}

#[derive(Default)]
struct Counter(usize);

fn counted(visit: impl FnOnce(&mut Counter)) -> usize {
    let mut counter = Counter::default();
    visit(&mut counter);
    counter.0
}

impl<'ast> Visit<'ast> for Counter {
    fn visit_expr_if(&mut self, expr: &'ast ExprIf) {
        self.0 += 1;
        visit::visit_expr_if(self, expr);
    }

    fn visit_expr_match(&mut self, expr: &'ast ExprMatch) {
        self.0 += usize::from(expr.arms.len() > 1);
        visit::visit_expr_match(self, expr);
    }

    fn visit_pat_guard(&mut self, pat: &'ast PatGuard) {
        self.0 += 1;
        visit::visit_pat_guard(self, pat);
    }

    fn visit_expr_for_loop(&mut self, expr: &'ast ExprForLoop) {
        self.0 += 1;
        visit::visit_expr_for_loop(self, expr);
    }

    fn visit_expr_while(&mut self, expr: &'ast ExprWhile) {
        self.0 += 1;
        visit::visit_expr_while(self, expr);
    }

    fn visit_local(&mut self, local: &'ast Local) {
        self.0 += usize::from(
            local
                .init
                .as_ref()
                .is_some_and(|init| init.diverge.is_some()),
        );
        visit::visit_local(self, local);
    }

    fn visit_expr_binary(&mut self, expr: &'ast ExprBinary) {
        self.0 += usize::from(begins_sequence(expr));
        visit::visit_expr_binary(self, expr);
    }

    fn visit_item(&mut self, _item: &'ast Item) {}

    fn visit_macro(&mut self, mac: &'ast Macro) {
        self.0 += in_macro(&mac.tokens);
    }
}

const fn is_logical(op: &BinOp) -> bool {
    matches!(op, BinOp::And(_) | BinOp::Or(_))
}

fn begins_sequence(expr: &ExprBinary) -> bool {
    is_logical(&expr.op) && !continues(&expr.left, &expr.op)
}

fn continues(left: &Expr, op: &BinOp) -> bool {
    matches!(left, Expr::Binary(inner)
        if discriminant(&inner.op) == discriminant(op))
}

fn in_macro(tokens: &TokenStream) -> usize {
    Punctuated::<Expr, Token![,]>::parse_terminated
        .parse2(tokens.clone())
        .map_or_else(
            |_| in_groups(tokens.clone()),
            |exprs| {
                exprs
                    .iter()
                    .map(|expr| counted(|counter| counter.visit_expr(expr)))
                    .sum()
            },
        )
}

fn in_groups(tokens: TokenStream) -> usize {
    tokens
        .into_iter()
        .map(|tree| match tree {
            TokenTree::Group(group) => in_group(&group),
            _ => 0,
        })
        .sum()
}

fn in_group(group: &Group) -> usize {
    statements(group).map_or_else(
        || in_groups(group.stream()),
        |stmts| {
            stmts
                .iter()
                .map(|stmt| counted(|counter| counter.visit_stmt(stmt)))
                .sum()
        },
    )
}

fn statements(group: &Group) -> Option<Vec<Stmt>> {
    (group.delimiter() == Delimiter::Brace)
        .then(|| Block::parse_within.parse2(group.stream()).ok())
        .flatten()
}

#[cfg(test)]
mod tests;
