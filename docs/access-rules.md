# Access rules: the anonymous member of a document that names everything

A domain model names its parts. An entity is `MyEntity`, an attribute is
`MyEntity.MyAttribute`, an association is `MyModule.MyEntity_MyOther`. An
**access rule is not named at all** - it is an entry in a list, told apart
only by the roles it allows and the constraint it carries.

That is the same difficulty a microflow node has, in the one document type
that otherwise has none, and it is answered the same way: a selector,
resolved against the entity and refused when it matches none or several.

Measured on Studio Pro 10.24.13, over 1,885 rules in one working copy and
1,735 in another, across two apps' worth of entities.

## The shape

Ten keys, no surprises in the shape. What is worth writing down is what the
values mean together, because three of them read as independent and are not.

```
DomainModels$AccessRule
  AllowCreate                 bool      false 1,158 / true 727
  AllowDelete                 bool      false   989 / true 896
  AllowedModuleRoles          [1, "MyModule.MyRole", ...]
  DefaultMemberAccessRights   "ReadWrite" 801 | "None" 742 | "ReadOnly" 342
  Documentation               str
  MemberAccesses              [3, DomainModels$MemberAccess, ...]
  XPathConstraint             str       empty in 1,081 of 1,885
  XPathConstraintCaption      str       non-empty in 1 of 1,885
```

⚠️ **`XPathConstraint` is spelled with a capital P**, where a microflow's
database retrieve spells the same idea `XpathConstraint`. A sweep for one
spelling finds none of the other and reports a model with no constraints.

🔑 **`DefaultMemberAccessRights` is not what the members get.** It is what a
member *added later* will get - `add_attribute` reads it for exactly that.
The members' own rights are one `AccessRights` per `MemberAccess`.

## A rule with no role was not found once

0 of 1,885. A rule is the permission *of* some roles, so an empty one grants
nothing to nobody. Emptying a rule's role list is a deletion wearing an edit's
clothes, and `edit_access_rule` refuses it.

## 🔑 One role in several rules of one entity is the normal case

| rules of one entity naming the same role | entities |
|---|---|
| two | 77 |
| three | 172 |
| four | 43 |
| five | 1 |

So a bare `{"role": "MyModule.MyRole"}` is **usually ambiguous**, and the
rules add up rather than conflict: this is how a role gets a wide rule for
reading and a narrow one for deleting. Splitting one rule in two and leaving
the same role in both is an ordinary shape, not a mistake.

It also means the shape worth watching for is the opposite one: **a rule
shared by a role that should see everything and a role that should see its own
rows only**, with no XPath. The narrow role gets the wide one's reach, and
nothing anywhere reports it - not `mx check`, not the runtime. The entity's
own XPath on a *neighbouring* entity reads as if the restriction were in
place.

## 🔑🔑 Every rule of an entity lists the same members. No exception.

| | entities with rules | all rules list the same member set |
|---|---|---|
| working copy A | 575 | **575** |
| working copy B | 565 | **565** |

1,140 of 1,140, zero divergence. The *rights* differ between rules - in 579 of
them - and in 3 entities of 1,140 the member **order** differs. The set never
does.

This is what makes a new rule buildable without a metamodel. A rule carries
one `MemberAccess` per member of the entity **and of every ancestor it has**,
each named by the entity that declares it - and an ancestor is usually in
another module, which is another unit. Measured elsewhere: 201 of 241
specialisations in one app have their parent outside their own module.

So `add_access_rule` **copies** the member list from a sibling rule on the
same entity, rights and order included, rather than reconstructing the
inheritance chain. The gabarito is in the document being edited.

An entity with **no** rule has no sibling to copy, and what Studio Pro writes
for the first rule on an entity has not been read back. That is a refusal, not
a guess at a member list.

## What adding a rule does not do

It adds no member and removes none, so it cannot produce the `CE0066` state
that [adding-an-attribute.md](adding-an-attribute.md) has to work to avoid,
and it needs none of that note's cross-module refusals. The consistency
Mendix checks is between the entity's members and the members its rules
mention; a new rule that mentions exactly what its siblings mention leaves
that untouched.

⚠️ **Taking a member out of one rule is the `CE0066` state**, not a narrower
permission. Narrowing a rule is a change to its roles, its XPath and its
rights - which is why `edit_access_rule` has no way to touch members at all.

## A caveat about ordering, found while testing

The ops of one call are applied in order, each against the result of the one
before. Splitting a shared rule is therefore two ops where the second cannot
select by the role the first just removed. Select the source rule by `index`,
or copy from a rule the first op did not touch. The refusal is readable when
it happens - it lists every rule of the entity - but it is the kind of thing
worth knowing before the first run rather than after it.
